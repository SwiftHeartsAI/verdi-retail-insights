"""
Build the search index for the policy documents.

The index is a small SQLite file, data/policy_index.db (not stored in git),
with three parts:

  sections        one row per citable section, with its document details and,
                  for sections a newer memo replaced, the id of the replacement
  sections_fts    a full-text (keyword) index of the same sections. FTS5 is
                  SQLite's built-in search engine; the "porter" option matches
                  word forms, so "returning" finds "returns"
  embedding_cache section embeddings from Azure OpenAI, kept across rebuilds
                  so unchanged sections are never paid for twice

ensure_index() is cheap to call on every page load: it only rebuilds when a
policy document has changed, or when embeddings have just been switched on.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Callable

import numpy as np

from insights import llm
from policy import POLICY_DIR
from policy.corpus import Document, Section, load_corpus, superseded_sections

INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "policy_index.db"

# A function that turns a list of texts into a list of embeddings. Tests pass
# a fake one; the app uses Azure (or None for keyword-only search).
Embedder = Callable[[list[str]], list[list[float]]]


def default_embedder() -> tuple[Embedder | None, str]:
    """(embed function, model name) from .env, or (None, "") if not set up."""
    if llm.embeddings_configured():
        return llm.embed_texts, llm.embedding_model()
    return None, ""


# Bump this whenever the way documents are split or stored changes, so
# existing indexes are rebuilt even though the documents themselves didn't change.
INDEX_FORMAT = "2"  # 2: document introductions indexed as section 0


def corpus_fingerprint(folder: Path = POLICY_DIR) -> str:
    """A short hash of every policy file (and the index format), so any edit triggers a rebuild."""
    h = hashlib.sha256(INDEX_FORMAT.encode())
    for path in sorted(folder.glob("*.md")):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def embedding_text(doc: Document, s: Section) -> str:
    """What gets embedded for a section: where it sits, plus its text."""
    return f"{doc.short_name} §{s.number}, {s.parent_heading}: {s.heading}\n{s.text}"


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row  # rows can be read by column name
    return con


def _create_tables(con: sqlite3.Connection) -> None:
    con.executescript(
        """
        DROP TABLE IF EXISTS sections;
        DROP TABLE IF EXISTS sections_fts;
        DROP TABLE IF EXISTS meta;
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE sections (
            section_id     TEXT PRIMARY KEY,   -- 'RET-001 §4.1'
            doc_id         TEXT,
            number         TEXT,               -- '4.1'
            heading        TEXT,
            parent_heading TEXT,
            doc_title      TEXT,
            short_name     TEXT,               -- 'Returns policy', used in citations
            version        TEXT,
            effective_date TEXT,
            audience       TEXT,               -- 'all_associates' or 'managers'
            text           TEXT,
            replaced_by    TEXT,               -- newer section id, or NULL
            embedding      BLOB                -- float32 vector, or NULL
        );
        -- section_id is stored but not searched (UNINDEXED).
        CREATE VIRTUAL TABLE sections_fts USING fts5(
            section_id UNINDEXED, heading, parent_heading, short_name, text,
            tokenize = 'porter unicode61'
        );
        -- Never dropped: survives rebuilds so embeddings aren't recomputed.
        CREATE TABLE IF NOT EXISTS embedding_cache (
            text_hash TEXT, model TEXT, vector BLOB, PRIMARY KEY (text_hash, model)
        );
        """
    )


def _embeddings_for(con, texts: list[str], embed: Embedder, model: str) -> list[bytes]:
    """Embeddings as bytes, from the cache where possible, from Azure otherwise."""
    hashes = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
    cached = {
        row["text_hash"]: row["vector"]
        for row in con.execute("SELECT text_hash, vector FROM embedding_cache WHERE model = ?", (model,))
    }
    todo = [i for i, h in enumerate(hashes) if h not in cached]
    if todo:
        new_vectors = embed([texts[i] for i in todo])
        for i, vec in zip(todo, new_vectors):
            # float32 halves the size and is plenty precise for similarity.
            blob = np.asarray(vec, dtype=np.float32).tobytes()
            cached[hashes[i]] = blob
            con.execute("INSERT OR REPLACE INTO embedding_cache VALUES (?, ?, ?)", (hashes[i], model, blob))
    return [cached[h] for h in hashes]


def build_index(path: Path = INDEX_PATH, folder: Path = POLICY_DIR,
                embed: Embedder | None = None, model: str = "") -> dict:
    """(Re)build the index from the policy documents. Returns a few counts."""
    docs = load_corpus(folder)
    replaced = superseded_sections(docs)
    pairs = [(d, s) for d in docs for s in d.sections]

    con = _connect(path)
    with con:  # one transaction: the index is either fully rebuilt or untouched
        _create_tables(con)
        blobs = [None] * len(pairs)
        if embed is not None:
            blobs = _embeddings_for(con, [embedding_text(d, s) for d, s in pairs], embed, model)
        for (d, s), blob in zip(pairs, blobs):
            con.execute(
                "INSERT INTO sections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (s.section_id, d.doc_id, s.number, s.heading, s.parent_heading, d.title,
                 d.short_name, d.version, d.effective_date.isoformat(), d.audience, s.text,
                 replaced.get(s.section_id), blob),
            )
            con.execute("INSERT INTO sections_fts VALUES (?,?,?,?,?)",
                        (s.section_id, s.heading, s.parent_heading, d.short_name, s.text))
        con.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("fingerprint", corpus_fingerprint(folder)),
            # The model actually used ("" = keyword-only)...
            ("embedding_model", model if embed is not None else ""),
            # ...and the one .env asked for, so a failed attempt isn't retried
            # on every page load (only when the setting or documents change).
            ("embedding_setting", model),
        ])
    con.close()
    return {"documents": len(docs), "sections": len(pairs), "embedded": embed is not None}


def index_info(path: Path = INDEX_PATH) -> dict:
    """What the current index holds: fingerprint, embedding model, section count."""
    if not path.exists():
        return {}
    con = _connect(path)
    try:
        info = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}
        info["sections"] = con.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
    except sqlite3.Error:
        info = {}  # an old or damaged file: treat as missing
    con.close()
    return info


def ensure_index(path: Path = INDEX_PATH, folder: Path = POLICY_DIR) -> dict:
    """Rebuild only when the documents or the embedding setting changed."""
    embed, model = default_embedder()
    info = index_info(path)
    up_to_date = (info.get("fingerprint") == corpus_fingerprint(folder)
                  and info.get("embedding_setting", "") == model)
    if not up_to_date:
        try:
            build_index(path, folder, embed, model)
        except Exception:
            if embed is None:
                raise
            # Azure embeddings failed (network, wrong deployment name...):
            # fall back to a keyword-only index rather than no search at all,
            # remembering which setting was tried.
            build_index(path, folder, None, "")
            con = _connect(path)
            with con:
                con.execute("UPDATE meta SET value = ? WHERE key = 'embedding_setting'", (model,))
            con.close()
        info = index_info(path)
    return info
