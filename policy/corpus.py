"""
Load the Verdi policy documents and split them into numbered sections.

Each document in docs/policies/ is a Markdown file that starts with a small
metadata block between two "---" lines, for example:

    ---
    doc_id: RET-001
    title: Returns, Exchanges and Price Adjustment Policy
    short_name: Returns policy
    version: 3.0
    effective_date: 2026-03-01
    owner: Store Operations
    audience: all_associates
    supersedes: RET-001 §4.1 -> §2.1   (optional: an older section, and the
                                        section of this document replacing it)
    ---

The body uses numbered headings: "## 4. Price adjustments" for a section and
"### 4.1 Price adjustment window" for a subsection. Each subsection (or a
section with no subsections) becomes one Section, which is what the assistant
searches and cites, e.g. "Returns policy §4.1".

Any text between the "# Title" line and the first numbered heading (an
introduction, e.g. a store's opening hours) becomes section "0", cited as
"Opening and closing, introduction".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from policy import POLICY_DIR

# Metadata every document must have.
REQUIRED_FIELDS = ["doc_id", "title", "short_name", "version", "effective_date", "owner", "audience"]
# Who a document is for. Associates can't see "managers" documents.
AUDIENCES = {"all_associates", "managers"}

# "## 4. Price adjustments"  ->  number "4", title "Price adjustments"
SECTION_RE = re.compile(r"^##\s+(\d+)\.\s+(.+)$")
# "### 4.1 Price adjustment window"  ->  number "4.1", title "Price adjustment window"
SUBSECTION_RE = re.compile(r"^###\s+(\d+\.\d+)\s+(.+)$")
# "RET-001 §4.1 -> §2.1"  ->  doc "RET-001", section "4.1", replaced by this doc's "2.1"
# (the "-> §2.1" part is optional; without it the whole document is the replacement)
SUPERSEDES_RE = re.compile(r"([A-Z]+-[\w-]+)\s+§(\d+(?:\.\d+)?)(?:\s*->\s*§(\d+(?:\.\d+)?))?")


@dataclass
class Section:
    """One citable piece of a document, e.g. Returns policy §4.1."""
    doc_id: str
    number: str          # "4.1", or "1" for a section with no subsections
    heading: str         # "Price adjustment window"
    parent_heading: str  # "Price adjustments" (the ## heading it sits under)
    text: str

    @property
    def section_id(self) -> str:
        """Unique id across all documents, e.g. 'RET-001 §4.1'."""
        return f"{self.doc_id} §{self.number}"


@dataclass
class Document:
    doc_id: str
    title: str
    short_name: str
    version: str
    effective_date: date
    owner: str
    audience: str
    path: Path
    # [(older doc_id, older section number, replacing section number in this doc or "")]
    supersedes: list[tuple[str, str, str]] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)


def _split_front_matter(text: str, path: Path) -> tuple[dict, str]:
    """Return (metadata dict, body) from a file that starts with '---' lines."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{path.name}: must start with a '---' metadata block")
    try:
        end = lines.index("---", 1)  # the closing "---"
    except ValueError:
        raise ValueError(f"{path.name}: metadata block is not closed with '---'") from None
    meta = {}
    for line in lines[1:end]:
        if line.strip():
            key, _, value = line.partition(":")  # split at the first colon only
            meta[key.strip()] = value.strip()
    return meta, "\n".join(lines[end + 1:])


def _split_sections(doc_id: str, body: str) -> list[Section]:
    """Cut the body into Sections at each ## and ### numbered heading."""
    sections: list[Section] = []
    parent_number = parent_heading = None
    # Text before the first numbered heading is the introduction (section "0").
    current = Section(doc_id, "0", "Introduction", "Introduction", "")
    buffer: list[str] = []

    def finish():
        # Save the Section we were filling, with its text tidied up.
        if current is not None:
            current.text = "\n".join(buffer).strip()
            sections.append(current)

    for line in body.splitlines():
        if m := SECTION_RE.match(line):
            finish()
            parent_number, parent_heading = m.group(1), m.group(2).strip()
            # Start a section-level piece; it is dropped later if it stays
            # empty because all of its text lives in subsections.
            current = Section(doc_id, parent_number, parent_heading, parent_heading, "")
            buffer = []
        elif m := SUBSECTION_RE.match(line):
            finish()
            number = m.group(1)
            if parent_number is None or not number.startswith(parent_number + "."):
                raise ValueError(f"{doc_id}: subsection {number} is not under a matching ## section")
            current = Section(doc_id, number, m.group(2).strip(), parent_heading, "")
            buffer = []
        elif line.startswith("# "):
            continue  # the document title, already in the metadata
        else:
            buffer.append(line)
    finish()
    # Keep only pieces that have text (an intro paragraph under a ## heading counts).
    return [s for s in sections if s.text]


def load_document(path: Path) -> Document:
    meta, body = _split_front_matter(path.read_text(encoding="utf-8"), path)
    missing = [f for f in REQUIRED_FIELDS if not meta.get(f)]
    if missing:
        raise ValueError(f"{path.name}: missing metadata {missing}")
    if meta["audience"] not in AUDIENCES:
        raise ValueError(f"{path.name}: audience must be one of {sorted(AUDIENCES)}")
    doc = Document(
        doc_id=meta["doc_id"],
        title=meta["title"],
        short_name=meta["short_name"],
        version=meta["version"],
        effective_date=date.fromisoformat(meta["effective_date"]),
        owner=meta["owner"],
        audience=meta["audience"],
        path=path,
        supersedes=SUPERSEDES_RE.findall(meta.get("supersedes", "")),
    )
    doc.sections = _split_sections(doc.doc_id, body)
    if not doc.sections:
        raise ValueError(f"{path.name}: no numbered sections found")
    return doc


def load_corpus(folder: Path = POLICY_DIR) -> list[Document]:
    """Every policy document in the folder, sorted by doc_id."""
    docs = [load_document(p) for p in sorted(folder.glob("*.md"))]
    return sorted(docs, key=lambda d: d.doc_id)


def superseded_sections(docs: list[Document]) -> dict[str, str]:
    """Map each replaced section id to the section id replacing it.

    e.g. {'RET-001 §4.1': 'MEMO-2026-10 §2.1'}. When the memo doesn't name a
    section, its first section stands in for the whole document.
    """
    return {
        f"{old_doc} §{old_num}": f"{d.doc_id} §{new_num or d.sections[0].number}"
        for d in docs for old_doc, old_num, new_num in d.supersedes
    }
