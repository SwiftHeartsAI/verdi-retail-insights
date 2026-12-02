"""
Find the policy sections that best match an associate's question.

search() runs up to two searches and merges them:
  1. Keyword search (always): SQLite FTS5 with BM25 ranking, which scores a
     section higher when it contains more of the question's rarer words.
     A small retail synonym list helps everyday wording ("money back") find
     policy wording ("refund").
  2. Meaning search (always, except in offline mode with no Azure): the question's embedding is
     compared with every section's embedding (cosine similarity).

The two ranked lists are merged with reciprocal rank fusion: each section
scores 1 / (60 + its rank) in each list, added up. It's simple, needs no
tuning, and a section near the top of either list rises.

Then two business rules:
  - Audience: associates never see sections from manager-only documents.
  - Newer rules win: when a memo replaced a section, the memo's section is
    returned in its place, with the older one attached for context.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from policy.index import INDEX_PATH, Embedder, default_embedder

TOP_K = 8          # sections sent to the answer step (they are short: 90 words at most)
CANDIDATES = 20    # sections taken from each search before merging
RRF_K = 60         # the standard reciprocal rank fusion constant

ROLES = {"associate", "manager"}

# Words too common to help find a section.
STOPWORDS = set("""
a an and are as at be been but by can could do does for from get got has have how i if in
is it its me my of on or our should so that the their them then there these they this to
was we what when where which who why will with would you your am im any about after before
need want tell know please verdi store
""".split())

# Everyday words -> words the policies use. Keys and values are single words
# (after lower-casing); the extra words are added to the keyword search.
SYNONYMS = {
    "refund": ["return"], "money": ["refund"], "back": ["refund"], "bring": ["return"],
    "receipts": ["receipt"], "sick": ["call", "out"], "callout": ["call", "out"],
    "shoplifter": ["theft", "stealing"], "shoplifting": ["theft", "stealing"],
    "steal": ["theft", "stealing"], "stole": ["theft", "stealing"], "robbery": ["weapon", "violence"],
    "hurt": ["injury", "injured"], "fell": ["injury", "spill", "hurt"], "slipped": ["spill", "injury", "hurt"],
    "fall": ["injury", "spill", "hurt"], "slip": ["spill", "injury", "hurt"],
    "hurricane": ["storm", "closure"], "storm": ["hurricane", "closure"],
    "paycheck": ["pay"], "overtime": ["pay"], "paid": ["pay"], "salary": ["pay"],
    "vacation": ["time", "off", "pto"], "pto": ["time", "off"],
    "punch": ["clock", "timecard"], "clocked": ["clock", "punch"],
    "markdown": ["clearance", "price"], "cheaper": ["price", "adjustment"],
    "harass": ["harassment"], "harassed": ["harassment"], "harassing": ["harassment"],
    "touching": ["harassment"], "touched": ["harassment"], "uncomfortable": ["harassment"],
    "creepy": ["harassment"], "bullying": ["harassment"], "racist": ["discrimination", "harassment"],
    "sexist": ["harassment", "discrimination"], "jokes": ["harassment"],
    "outfit": ["dress"], "clothes": ["dress"], "shoes": ["footwear"], "sandals": ["footwear"],
    "fake": ["counterfeit"], "bill": ["bills"], "till": ["drawer", "register"],
    "short": ["variance"],
    "swap": ["swap", "exchange"], "boss": ["manager"],
}


@dataclass
class Hit:
    """One search result: a section, why it ranked, and any older rule it replaces."""
    section_id: str
    doc_id: str
    number: str
    heading: str
    parent_heading: str
    doc_title: str
    short_name: str
    version: str
    effective_date: str
    audience: str
    text: str
    score: float = 0.0                 # merged rank score (higher is better)
    keyword_rank: int | None = None    # 1 = best keyword match, None = not matched
    vector_rank: int | None = None     # 1 = closest in meaning, None = not used
    vector_similarity: float | None = None  # cosine similarity, -1 to 1
    replaces: "Hit | None" = None      # the older section this one replaced

    @property
    def citation(self) -> str:
        """How the section is cited to associates, e.g. 'Returns policy §4.1'."""
        if self.number == "0":
            return f"{self.short_name}, introduction"
        return f"{self.short_name} §{self.number}"


def query_terms(question: str) -> list[str]:
    """The question's useful words, plus synonyms, with no repeats."""
    words = re.findall(r"[a-z0-9]+", question.lower())
    terms: list[str] = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        for t in [w, *SYNONYMS.get(w, [])]:
            if t not in terms:
                terms.append(t)
    return terms


def _row_to_hit(row: sqlite3.Row) -> Hit:
    return Hit(**{k: row[k] for k in Hit.__dataclass_fields__ if k in row.keys()})


def _keyword_ranking(con, terms: list[str]) -> list[str]:
    """Section ids, best first, from the FTS5 keyword index."""
    if not terms:
        return []
    # Each term in double quotes (so words like "or" or "not" aren't read as
    # search operators), joined with OR: a section needn't contain every word.
    match = " OR ".join(f'"{t}"' for t in terms)
    # bm25() is lower = better. The weights favour matches in the heading
    # (section_id column first, unsearched, so weight 0).
    rows = con.execute(
        "SELECT section_id FROM sections_fts WHERE sections_fts MATCH ? "
        "ORDER BY bm25(sections_fts, 0, 3.0, 1.5, 1.0, 1.0) LIMIT ?",
        (match, CANDIDATES),
    ).fetchall()
    return [r["section_id"] for r in rows]


def _vector_ranking(con, question: str, embed: Embedder) -> list[tuple[str, float]]:
    """(section id, cosine similarity), best first, by meaning."""
    rows = con.execute("SELECT section_id, embedding FROM sections WHERE embedding IS NOT NULL").fetchall()
    if not rows:
        return []
    matrix = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    q = np.asarray(embed([question])[0], dtype=np.float32)
    # Cosine similarity = dot product of the vectors divided by their lengths.
    sims = matrix @ q / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(q) + 1e-9)
    order = np.argsort(-sims)[:CANDIDATES]
    return [(rows[i]["section_id"], float(sims[i])) for i in order]


def search(question: str, role: str = "associate", k: int = TOP_K,
           path: Path = INDEX_PATH, embed: Embedder | None | bool = True) -> list[Hit]:
    """Top k policy sections for the question, as seen by this role.

    embed=True uses the Azure embedder from .env; pass a function to use
    another (tests), or None for keywords only. If the embedding call fails,
    the keyword results are still returned rather than nothing.
    """
    if role not in ROLES:
        raise ValueError(f"role must be one of {sorted(ROLES)}")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # read-only
    con.row_factory = sqlite3.Row
    try:
        rows = {r["section_id"]: r for r in con.execute("SELECT * FROM sections")}
        keyword = _keyword_ranking(con, query_terms(question))

        if embed is True:
            embed, _ = default_embedder()
        vector: list[tuple[str, float]] = []
        if embed is not None:
            try:
                vector = _vector_ranking(con, question, embed)
            except Exception:
                vector = []  # Azure unreachable: keyword results still work
    finally:
        con.close()

    # Merge the two rankings (reciprocal rank fusion).
    hits: dict[str, Hit] = {}

    def hit(section_id: str) -> Hit:
        if section_id not in hits:
            hits[section_id] = _row_to_hit(rows[section_id])
        return hits[section_id]

    for rank, sid in enumerate(keyword, start=1):
        h = hit(sid)
        h.keyword_rank, h.score = rank, h.score + 1 / (RRF_K + rank)
    for rank, (sid, sim) in enumerate(vector, start=1):
        h = hit(sid)
        h.vector_rank, h.vector_similarity = rank, sim
        h.score += 1 / (RRF_K + rank)

    ranked = sorted(hits.values(), key=lambda h: h.score, reverse=True)

    # Business rules: audience filter, then newer sections replace older ones.
    results: list[Hit] = []
    seen: dict[str, Hit] = {}
    for h in ranked:
        if role == "associate" and h.audience == "managers":
            continue
        replaced_by = rows[h.section_id]["replaced_by"]
        if replaced_by:
            newer = seen.get(replaced_by)
            if newer is None:
                # The memo section takes the older section's place in the list.
                newer = hits.get(replaced_by) or _row_to_hit(rows[replaced_by])
                newer.score = max(newer.score, h.score)
                results.append(newer)
                seen[replaced_by] = newer
            newer.replaces = h
            continue
        if h.section_id in seen:
            continue  # already added as a replacement
        results.append(h)
        seen[h.section_id] = h

    results.sort(key=lambda h: h.score, reverse=True)
    return results[:k]
