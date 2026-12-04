"""Fuzzy matching helpers for checking OCR'd documents against stored records (claims, KYC).

Pure functions with no business rules: they say how alike two values are, and callers decide what that means.
"""

import re
from datetime import date
from difflib import SequenceMatcher

MONTHS = {
    m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)
}
TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "kumari", "master"}


def parse_date(raw: str) -> date | None:
    """ISO (2026-11-21), day-first numeric (21/11/2026, 21-11-26), '21 Nov 2026' or 'November 21, 2026'."""
    raw = raw.strip().lower()
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", raw)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b", raw)  # Indian format: day first
        if m:
            d, mo, y = map(int, m.groups())
        else:
            m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([a-z]{3})[a-z]*\.?[\s\-,]+(\d{4})\b", raw)
            if m:
                d, mo, y = int(m.group(1)), MONTHS.get(m.group(2)), int(m.group(3))
            else:
                m = re.search(r"\b([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", raw)
                if not m:
                    return None
                mo, d, y = MONTHS.get(m.group(1)), int(m.group(2)), int(m.group(3))
    if not mo:
        return None
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _token_score(x: str, y: str) -> float:
    if len(x) == 1 or len(y) == 1:  # an initial matches a name starting with that letter
        return 0.9 if x[0] == y[0] else 0.0
    return SequenceMatcher(None, x, y).ratio()


def name_similarity(a: str, b: str) -> float:
    """0..1, ignoring order, case and titles. Every part of the shorter name must match a part of the other.

    'Mrs. A. Verma' vs 'Asha Verma' scores 0.9, and 'Asha Varma' (an OCR slip) 0.8. 'Ravi Verma' vs
    'Asha Verma' scores low, because sharing a surname isn't enough.
    """
    ta = [t for t in re.findall(r"[a-z]+", a.lower()) if t not in TITLES]
    tb = [t for t in re.findall(r"[a-z]+", b.lower()) if t not in TITLES]
    if not ta or not tb:
        return 0.0
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return min(max(_token_score(x, y) for y in long_) for x in short)
