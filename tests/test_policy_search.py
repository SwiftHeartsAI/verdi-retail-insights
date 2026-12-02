"""Tests for policy search: keyword ranking, the meaning (embedding) search,
the manager-only filter and newer memo rules replacing older ones.

Each test builds its own index in a temporary folder, so they never touch
data/policy_index.db and never call Azure (a fake embedder stands in).

Run:  pytest -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from policy.index import build_index, ensure_index, index_info  # noqa: E402
from policy.retrieve import query_terms, search  # noqa: E402

# A pretend embedding model: each text becomes a count of a few "concepts".
# Words that share a concept end up close together, the way a real model puts
# "heels" near "footwear", even though the words themselves never match.
CONCEPTS = {
    "footwear": {"footwear", "shoes", "sneakers", "heels", "boots", "toe"},
    "money": {"refund", "refunds", "cash", "money", "pay"},
    "danger": {"weapon", "violence", "threatens", "gun", "knife"},
}


def fake_embed(texts):
    vectors = []
    for text in texts:
        words = set(text.lower().replace(",", " ").replace(".", " ").split())
        # +0.01 so no vector is all zeros (which has no direction).
        vectors.append([len(words & vocab) + 0.01 for vocab in CONCEPTS.values()])
    return vectors


@pytest.fixture(scope="module")
def keyword_index(tmp_path_factory):
    path = tmp_path_factory.mktemp("idx") / "policy_index.db"
    build_index(path)
    return path


@pytest.fixture(scope="module")
def hybrid_index(tmp_path_factory):
    path = tmp_path_factory.mktemp("idx") / "policy_index.db"
    build_index(path, embed=fake_embed, model="fake")
    return path


def top(question, path, role="associate", k=3, embed=None):
    return [h.section_id for h in search(question, role, k=k, path=path, embed=embed)]


# Everyday questions and the section that must come back in the top 3.
@pytest.mark.parametrize("question, expected", [
    ("Can a customer return a final sale item?", "RET-001 §3.1"),
    ("customer wants money back without a receipt", "RET-001 §2.1"),
    ("A customer slipped near register 2, what do I do?", "SAF-001 §1.1"),
    ("I think someone is shoplifting", "LP-001 §2.1"),
    ("what shoes can I wear", "HB-001 §3.2"),
    ("my drawer is $12 short", "CASH-001 §4.2"),
    ("someone called saying they're from corporate and want gift card numbers", "LP-001 §4.1"),
    ("hurricane coming, are we closing", "OPS-001 §4.1"),
    ("how do I request vacation", "SCH-001 §3.1"),
    ("I forgot to clock out", "SCH-001 §4.2"),
])
def test_everyday_questions_find_the_right_section(keyword_index, question, expected):
    assert expected in top(question, keyword_index)


def test_newer_memo_replaces_older_rule(keyword_index):
    hits = search("How long does a customer have to get a price adjustment?", path=keyword_index, embed=None)
    ids = [h.section_id for h in hits]
    assert "MEMO-2026-10 §2.1" in ids
    assert "RET-001 §4.1" not in ids  # the old 7-day rule is never returned on its own
    memo = hits[ids.index("MEMO-2026-10 §2.1")]
    assert memo.replaces is not None and memo.replaces.section_id == "RET-001 §4.1"
    assert memo.citation == "Policy update memo §2.1"


def test_holiday_window_uses_memo(keyword_index):
    ids = top("holiday return deadline", keyword_index)
    assert "MEMO-2026-10 §3.1" in ids and "RET-001 §6.1" not in ids


def test_associates_never_see_manager_only_sections(keyword_index):
    question = "can a keyholder approve a $400 cash refund"
    assert not [s for s in top(question, keyword_index, k=10) if s.startswith("MGR-")]
    assert "MGR-001 §1.1" in top(question, keyword_index, role="manager")


def test_off_topic_question_finds_nothing(keyword_index):
    assert top("what is the capital of France", keyword_index) == []


def test_query_terms_drop_filler_and_add_synonyms():
    terms = query_terms("How do I get my money back?")
    assert "how" not in terms and "my" not in terms
    assert "refund" in terms


def test_search_operators_in_questions_are_harmless(keyword_index):
    # FTS5 treats OR, NOT, NEAR and quotes as operators; questions must not break it.
    assert isinstance(search('returns OR "NOT" NEAR( refund', path=keyword_index, embed=None), list)


def test_meaning_search_finds_what_keywords_miss(hybrid_index):
    # "heels" appears in no policy and has no synonym, so keywords alone find nothing...
    assert top("are heels ok", hybrid_index, embed=None) == []
    # ...but the embedding puts it next to the footwear rule.
    hits = search("are heels ok", path=hybrid_index, embed=fake_embed)
    assert "HB-001 §3.2" in [h.section_id for h in hits]
    assert all(h.keyword_rank is None for h in hits)
    assert hits[0].vector_rank == 1


def test_azure_failure_falls_back_to_keywords(hybrid_index):
    def broken_embed(texts):
        raise ConnectionError("Azure unreachable")
    assert "HB-001 §3.2" in top("what shoes can I wear", hybrid_index, embed=broken_embed)


def test_index_rebuilds_only_when_documents_change(tmp_path, monkeypatch):
    # Keyword-only, so the test never calls Azure even when .env has embeddings.
    import policy.index
    monkeypatch.setattr(policy.index, "default_embedder", lambda: (None, ""))
    docs = tmp_path / "docs"
    docs.mkdir()
    src = Path(__file__).resolve().parent.parent / "docs" / "policies" / "associate_handbook.md"
    (docs / "handbook.md").write_text(src.read_text())
    path = tmp_path / "idx.db"

    first = ensure_index(path, docs)
    assert ensure_index(path, docs) == first          # unchanged: no rebuild
    (docs / "handbook.md").write_text(src.read_text().replace("20% off", "25% off"))
    assert ensure_index(path, docs)["fingerprint"] != first["fingerprint"]
    assert index_info(path)["sections"] == first["sections"]


def test_failed_embeddings_fall_back_to_keywords_and_retry(tmp_path, monkeypatch):
    # Meaning search is required, so a failed embedding call is reported and
    # tried again on the next load instead of being remembered as "keywords only".
    import policy.index
    calls = []

    def broken_embed(texts):
        calls.append(len(texts))
        raise ConnectionError("Azure unreachable")

    monkeypatch.setattr(policy.index, "default_embedder", lambda: (broken_embed, "fake"))
    docs = tmp_path / "docs"
    docs.mkdir()
    src = Path(__file__).resolve().parent.parent / "docs" / "policies" / "associate_handbook.md"
    (docs / "handbook.md").write_text(src.read_text())
    path = tmp_path / "idx.db"

    info = ensure_index(path, docs)
    assert info["embedding_model"] == "" and "Azure unreachable" in info["embedding_error"]
    assert info["sections"] > 0                       # keyword search still works

    monkeypatch.setattr(policy.index, "default_embedder", lambda: (fake_embed, "fake"))
    info = ensure_index(path, docs)                   # Azure back: embeddings added
    assert info["embedding_model"] == "fake" and "embedding_error" not in info
    assert len(calls) == 1
