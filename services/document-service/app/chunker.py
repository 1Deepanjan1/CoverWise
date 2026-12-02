"""Section-aware chunking and metadata tagging.

1. Detect headings ("4. Waiting periods", "4.2 Maternity", "EXCLUSIONS") to split the text into sections.
2. Split long sections into chunks of ~500-800 tokens with ~15% overlap, never cutting a sentence.
3. Tag each chunk with its section type so retrieval can filter or boost later.
"""

import re
from dataclasses import dataclass, field

CHARS_PER_TOKEN = 4
TARGET_CHARS = 600 * CHARS_PER_TOKEN
MAX_CHARS = 800 * CHARS_PER_TOKEN
OVERLAP_CHARS = int(TARGET_CHARS * 0.15)

_NUMBERED = re.compile(r"^\d+(\.\d+)*\.?\s+[A-Za-z].{0,80}$")
_CAPS = re.compile(r"^[A-Z][A-Z0-9 &/,()-]{3,70}$")
# Sentence boundary, but not after abbreviations such as "Rs. 5,000" or "No. 4".
_SENTENCE = re.compile(r"(?<!\b[Rr]s\.)(?<!\bNo\.)(?<!\bDr\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+")

SECTION_TYPES = [
    ("exclusion", ("exclusion", "not covered", "excluded")),
    ("waiting_period", ("waiting period",)),
    ("claims", ("claim",)),
    ("cover", ("what is covered", "benefit", "sum assured", "network", "cover")),
]


@dataclass
class Section:
    title: str
    page_from: int
    page_to: int
    lines: list[str] = field(default_factory=list)


def is_heading(line: str) -> bool:
    line = line.strip()
    if not line or len(line) > 90 or line.endswith((".", ",", ";")):
        return False
    return bool(_NUMBERED.match(line) or _CAPS.match(line))


def section_type(title: str, text: str) -> str:
    title_l = title.lower()
    for stype, keywords in SECTION_TYPES:  # the section title decides first
        if any(k in title_l for k in keywords):
            return stype
    text_l = text.lower()[:400]
    for stype, keywords in SECTION_TYPES[:2]:  # body text can only signal the strongest types
        if any(k in text_l for k in keywords):
            return stype
    return "general"


def split_sections(pages: list[str]) -> list[Section]:
    sections = [Section("Overview", 1, 1)]
    for page_no, text in enumerate(pages, start=1):
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if is_heading(line):
                sections.append(Section(line, page_no, page_no))
            else:
                sections[-1].lines.append(line)
                sections[-1].page_to = page_no
    return [s for s in sections if s.lines]


def _join(lines: list[str]) -> str:
    """Rejoin PDF lines: keep a break after sentence ends and list items, otherwise join with a space."""
    out = ""
    for line in lines:
        if not out:
            out = line
        elif out.endswith((".", ":", "!", "?")) or line[:1].isupper() and len(line) < 80 and not out.endswith(","):
            out += "\n" + line
        else:
            out += " " + line
    return out


def _windows(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    sentences = _SENTENCE.split(text)
    chunks, current = [], ""
    for sentence in sentences:
        if current and len(current) + len(sentence) + 1 > TARGET_CHARS:
            chunks.append(current.strip())
            tail = current[-OVERLAP_CHARS:]
            current = tail[tail.find(" ") + 1 :] if " " in tail else tail
        current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current.strip())
    return chunks


MIN_OVERVIEW_CHARS = 200  # a cover block (title + version line) carries no facts; every chunk is title-prefixed


def chunk_document(pages: list[str]) -> list[dict]:
    chunks = []
    for sec in split_sections(pages):
        body = _join(sec.lines)
        if sec.title == "Overview" and len(body) < MIN_OVERVIEW_CHARS:
            continue
        stype = section_type(sec.title, body)
        for text in _windows(body):
            chunks.append(
                {
                    "ordinal": len(chunks),
                    "section": sec.title[:200],
                    "section_type": stype,
                    "page_from": sec.page_from,
                    "page_to": sec.page_to,
                    "content": text,
                }
            )
    return chunks
