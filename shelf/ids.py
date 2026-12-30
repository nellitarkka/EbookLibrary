"""Book identifier normalisation.

ISBN-13 is the canonical edition identifier in Shelf. ISBN-10s are validated
and converted, so a book listed with either form links to the same edition.
"""
from __future__ import annotations

import re

_STRIP = re.compile(r"[^0-9Xx]")


def clean(raw: str | None) -> str:
    return _STRIP.sub("", raw or "").upper()


def is_valid_isbn10(s: str) -> bool:
    if not re.fullmatch(r"\d{9}[\dX]", s):
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s))
    return total % 11 == 0


def isbn13_check_digit(first12: str) -> str:
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(first12))
    return str((10 - total % 10) % 10)


def is_valid_isbn13(s: str) -> bool:
    return bool(re.fullmatch(r"97[89]\d{10}", s)) and isbn13_check_digit(s[:12]) == s[12]


def isbn10_to_13(s: str) -> str:
    body = "978" + s[:9]
    return body + isbn13_check_digit(body)


def normalize_isbn(raw: str | None) -> str | None:
    """Return a valid ISBN-13 for any valid ISBN-10/13 input, else None."""
    s = clean(raw)
    if len(s) == 13 and is_valid_isbn13(s):
        return s
    if len(s) == 10 and is_valid_isbn10(s):
        return isbn10_to_13(s)
    return None


def classify(isbn10_raw: str | None, isbn13_raw: str | None) -> tuple[str | None, str]:
    """Pick the best ISBN-13 from a record carrying both fields.

    Returns (isbn13, status) with status in valid13 | valid10 | invalid | missing.
    """
    if (n := normalize_isbn(isbn13_raw)) is not None:
        return n, "valid13"
    if (n := normalize_isbn(isbn10_raw)) is not None:
        return n, "valid10"
    if clean(isbn10_raw) or clean(isbn13_raw):
        return None, "invalid"
    return None, "missing"
