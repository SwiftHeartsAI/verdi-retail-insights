"""Checks on the synthetic Verdi policy documents, so a typo in a heading or a
missing metadata field is caught before the assistant ever searches them.

Run:  pytest -q
"""

import sys
from pathlib import Path

import pytest

# Add the repo root to Python's import path so "import policy" works when
# pytest is run from any folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from policy.corpus import load_corpus, load_document, superseded_sections  # noqa: E402


@pytest.fixture(scope="module")
def docs():
    return load_corpus()


def test_all_documents_load(docs):
    assert len(docs) >= 10


def test_doc_ids_and_section_ids_are_unique(docs):
    doc_ids = [d.doc_id for d in docs]
    assert len(doc_ids) == len(set(doc_ids))
    section_ids = [s.section_id for d in docs for s in d.sections]
    assert len(section_ids) == len(set(section_ids))


def test_every_section_has_real_text(docs):
    for d in docs:
        for s in d.sections:
            assert len(s.text.split()) >= 5, f"{s.section_id} is too short to be useful"


def test_known_section_is_found(docs):
    returns = next(d for d in docs if d.doc_id == "RET-001")
    s = next(s for s in returns.sections if s.number == "4.1")
    assert s.heading == "Price adjustment window"
    assert s.parent_heading == "Price adjustments"
    assert "7 days" in s.text


def test_memo_replaces_real_sections_and_is_newer(docs):
    """The memo must point at sections that exist and take effect after them."""
    by_id = {d.doc_id: d for d in docs}
    all_sections = {s.section_id for d in docs for s in d.sections}
    replaced = superseded_sections(docs)
    assert replaced["RET-001 §4.1"] == "MEMO-2026-10 §2.1"
    assert replaced["RET-001 §6.1"] == "MEMO-2026-10 §3.1"
    for old_id, new_id in replaced.items():
        assert old_id in all_sections, f"{old_id} doesn't exist"
        assert new_id in all_sections, f"{new_id} doesn't exist"
        older, newer = by_id[old_id.split(" §")[0]], by_id[new_id.split(" §")[0]]
        assert newer.effective_date > older.effective_date


def test_there_is_a_manager_only_document(docs):
    assert any(d.audience == "managers" for d in docs)


def test_cross_references_point_at_real_documents(docs):
    """'See the Returns policy, section 3.1' style references must match a short name."""
    names = {d.short_name.lower() for d in docs} | {d.title.lower() for d in docs}
    for d in docs:
        for s in d.sections:
            for ref in ("Returns policy", "Cash Handling", "Loss Prevention Guidelines",
                        "Safety and Incident Reporting", "Opening and Closing"):
                if ref in s.text:
                    assert any(ref.lower() in n for n in names), f"{s.section_id} refers to unknown '{ref}'"


def test_bad_heading_is_rejected(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text(
        "---\ndoc_id: X-1\ntitle: T\nshort_name: T\nversion: 1\neffective_date: 2026-01-01\n"
        "owner: Ops\naudience: all_associates\n---\n## 1. Intro\n### 2.1 Wrong parent\nSome text here.\n"
    )
    with pytest.raises(ValueError, match="not under a matching"):
        load_document(bad)


def test_missing_metadata_is_rejected(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text("---\ndoc_id: X-1\n---\n## 1. Intro\nSome text here for the test.\n")
    with pytest.raises(ValueError, match="missing metadata"):
        load_document(bad)
