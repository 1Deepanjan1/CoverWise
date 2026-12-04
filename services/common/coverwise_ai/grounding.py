"""Answer grounding checks: every factual sentence must be cited, and its numbers and wording must come from
the documents it cites.

Run after citation validation and before an answer is shown. Sentences that fail are dropped. If no grounded
sentence is left, the assistant refuses instead of answering. Local and deterministic: no extra model call,
no cost.

The checks are deliberately simple:
- citation coverage: a sentence that states something (has content words) needs a [n] citation;
- numeric grounding: every amount, percentage, duration or count in a sentence must appear in a cited chunk
  (commas, currency signs and lakh/crore spellings are normalised first);
- lexical support: enough of the sentence's content words must appear in the cited chunks, so a citation
  stuck onto an invented sentence does not pass.
"""

import re
from dataclasses import dataclass, field

from coverwise_common import config

from .embeddings import tokenize

_CITE = re.compile(r"\[(\d{1,2})\]")
_SENTENCE = re.compile(r"(?<!\b[Rr]s\.)(?<!\bNo\.)(?<!\bDr\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+")
_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr)?\b", re.I)
_MULTIPLIER = {"lakh": 100_000, "lac": 100_000, "crore": 10_000_000, "cr": 10_000_000}
# Framing words a model adds around a quoted fact; they shouldn't count against lexical support.
_FRAMING = frozenset(tokenize("according policy document documents state stated says per mentioned wording plan"))
# Sentences that only point the reader elsewhere carry no facts and need no citation.
_NON_FACTUAL = re.compile(
    r"^(please )?(check|refer to|read|see|contact)\b|\b(full policy wording|coverwise support|customer support)\b",
    re.I,
)


def min_support() -> float:
    return float(config.env("RAG_MIN_SUPPORT", "0.5"))


@dataclass
class GroundingReport:
    answer: str
    supported: int = 0
    dropped: int = 0
    reasons: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)

    @property
    def score(self) -> float:
        total = self.supported + self.dropped
        return round(self.supported / total, 2) if total else 0.0

    def as_dict(self) -> dict:
        return {"supported_sentences": self.supported, "dropped_sentences": self.dropped, "score": self.score}


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(" ".join(text.split())) if s.strip()]


def numbers_in(text: str) -> set[str]:
    """Normalised numbers: "Rs. 5,00,000", "5 lakh" and "500000" all become "500000"."""
    out = set()
    for raw, unit in _NUMBER.findall(_CITE.sub(" ", text)):
        value = raw.replace(",", "")
        try:
            number = float(value)
        except ValueError:
            continue
        if unit:
            number *= _MULTIPLIER[unit.lower().rstrip("s")]
        out.add(f"{number:.2f}".rstrip("0").rstrip("."))
    return out


def _content(text: str) -> set[str]:
    return {t for t in tokenize(_CITE.sub(" ", text)) if not t.isdigit()} - _FRAMING


def check_sentence(sentence: str, sources: list[str]) -> str | None:
    """None when the sentence is grounded in its cited sources, otherwise the reason it isn't."""
    words = _content(sentence)
    if not sources:
        return None if not words or _NON_FACTUAL.search(sentence) else "uncited"
    joined = " ".join(sources)
    missing = numbers_in(sentence) - numbers_in(joined)
    if missing:
        return "number_not_in_source"
    if words:
        source_words = _content(joined)
        support = len(words & source_words) / len(words)
        if support < min_support():
            return "low_support"
    return None


def ground_answer(answer: str, chunks: dict[int, str]) -> GroundingReport:
    """Keep the sentences supported by the chunks they cite. `chunks` maps citation number → chunk text."""
    kept: list[str] = []
    report = GroundingReport(answer="")
    pending: list[str] = []  # an uncited sentence directly followed by a cited one shares that citation
    for sentence in split_sentences(answer):
        cited = [int(n) for n in _CITE.findall(sentence) if int(n) in chunks]
        if not cited and _content(sentence) and not _NON_FACTUAL.search(sentence):
            pending.append(sentence)
            continue
        sources = [chunks[n] for n in cited]
        for earlier in pending:
            reason = check_sentence(earlier, sources) if sources else "uncited"
            _record(report, kept, earlier, reason)
        pending = []
        _record(report, kept, sentence, check_sentence(sentence, sources))
    for earlier in pending:
        _record(report, kept, earlier, "uncited")
    report.answer = " ".join(kept)
    report.kept = kept
    return report


def settled_sentences(partial: str, chunks: dict[int, str]) -> list[str]:
    """Grounded sentences of a partial answer whose verdict can no longer change (for streaming).

    Trailing uncited sentences are held back: the next sentence's citation may still cover them.
    """
    sentences = split_sentences(partial)
    while sentences and not _CITE.search(sentences[-1]) and _content(sentences[-1]):
        if _NON_FACTUAL.search(sentences[-1]):
            break
        sentences.pop()
    return ground_answer(" ".join(sentences), chunks).kept if sentences else []


def _record(report: GroundingReport, kept: list[str], sentence: str, reason: str | None) -> None:
    if reason is None:
        kept.append(sentence)
        if _CITE.search(sentence):
            report.supported += 1
    else:
        report.dropped += 1
        report.reasons.append(reason)
