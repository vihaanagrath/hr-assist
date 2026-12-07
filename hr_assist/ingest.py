"""RAG steps 1-3: load the policy files, clean them, and split them into chunks.

One chunk = one numbered section of a policy (for example "3. Casual Leave").
Splitting on section boundaries keeps every rule together with its conditions
and exceptions, which a fixed-size splitter would cut apart.
"""
import re
from dataclasses import dataclass, asdict
from pathlib import Path

from . import config

FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
SECTION = re.compile(r"^## (.+)$", re.M)


@dataclass
class Chunk:
    chunk_id: str        # e.g. "02-3"  (document 02, section 3)
    doc_no: str
    doc_id: str
    doc_title: str
    version: str
    status: str          # Current / Superseded
    effective_date: str
    owner: str
    section_no: str
    section_title: str
    label: str           # the citation shown to the employee
    text: str            # the section body
    file_name: str
    is_fixture: bool

    def to_dict(self):
        return asdict(self)

    @property
    def search_text(self) -> str:
        """What gets embedded: title and heading are prepended so a short section still carries its topic."""
        return f"{self.doc_title} - {self.section_title}\n{self.text}"


def parse_front_matter(raw: str):
    """Step 1 (ingestion): read the metadata block at the top of a policy file."""
    meta, body = {}, raw
    m = FRONT_MATTER.match(raw)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip()] = value.strip().strip('"')
        body = raw[m.end():]
    return meta, body


def clean(body: str) -> str:
    """Step 2 (cleaning): drop the synthetic-document banner and collapse blank lines."""
    lines = [ln for ln in body.splitlines() if not ln.startswith("> **SYNTHETIC")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def chunk_document(path: Path, doc_no: str, is_fixture: bool = False) -> list[Chunk]:
    """Step 3 (chunking): one chunk per '## ' section."""
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    body = clean(body)
    title = meta.get("title", path.stem)
    version = meta.get("version", "")
    base = dict(doc_no=doc_no, doc_id=meta.get("doc_id", ""), doc_title=title, version=version,
                status=meta.get("status", "Current"), effective_date=meta.get("effective_date", ""),
                owner=meta.get("owner", ""), file_name=path.name, is_fixture=is_fixture)

    heads = list(SECTION.finditer(body))
    if not heads:  # a document with no numbered sections becomes a single chunk
        text = re.sub(r"^# .+\n", "", body).strip()
        return [Chunk(chunk_id=f"{doc_no}-all", section_no="", section_title="Full document",
                      label=f"{title} v{version}", text=text, **base)]

    chunks = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        text = body[h.end():end].strip()
        heading = h.group(1).strip()
        m = re.match(r"(\d+)\.\s+(.*)", heading)
        if m:
            sec_no, sec_title = m.group(1), m.group(2)
            label = f"{title} v{version}, section {sec_no} ({sec_title})"
        else:
            parts = re.split(r"\s+[—-]\s+", heading, maxsplit=1)
            sec_no, sec_title = parts[0], parts[-1]
            label = f"{title} v{version}, {heading}"
        slug = re.sub(r"[^A-Za-z0-9]+", "", sec_no) or str(i + 1)
        chunks.append(Chunk(chunk_id=f"{doc_no}-{slug}", section_no=sec_no, section_title=sec_title,
                            label=label, text=text, **base))
    return chunks


def load_all_chunks() -> list[Chunk]:
    """The 14 approved policies and guides, plus the two test fixtures (flagged, and hidden unless switched on)."""
    chunks = []
    for path in sorted(config.KB_DIR.glob("*.md")):
        chunks += chunk_document(path, doc_no=path.name[:2])
    fixtures = [("F1", "superseded"), ("F2", "conflicting")]
    for doc_no, folder in fixtures:
        for path in sorted((config.FIXTURE_DIR / folder).glob("*.md")):
            chunks += chunk_document(path, doc_no=doc_no, is_fixture=True)
    return chunks
