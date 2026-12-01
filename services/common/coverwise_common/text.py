"""Input sanitisation helpers."""

import re

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAGS = re.compile(r"<[^>]*>")


_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}$")


def normalize_email(value: str) -> str:
    """Validate email syntax and lowercase it.

    A regex is used instead of EmailStr because email-validator rejects the reserved
    `.test` TLD, which we deliberately use for fictional demo accounts.
    """
    value = value.strip().lower()
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise ValueError("Enter a valid email address")
    return value


def clean_text(value: str | None) -> str | None:
    """Strip HTML tags, control characters and surrounding whitespace."""
    if value is None:
        return None
    return _CONTROL.sub("", _TAGS.sub("", value)).strip()
