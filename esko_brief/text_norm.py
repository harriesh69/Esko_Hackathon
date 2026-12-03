"""Text normalization shared by classification and the spec diff.

normalize() makes two texts comparable without changing their meaning:
  - line breaks joined (a hyphen at a line end joins the word), all whitespace -> single spaces
  - curly quotes / apostrophes -> straight; en/em dashes and minus -> "-"
  - case folded
  - trailing punctuation (. , ; : !) removed
  - optional label prefix removed (e.g. "INGREDIENTS:")
"""

from __future__ import annotations

import re
import unicodedata

_QUOTES = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "′": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "″": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        " ": " ",
    }
)


def join_lines(text: str) -> str:
    """Join line breaks: 'Crys-\\ntallized' -> 'Crystallized', otherwise a space."""
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    return re.sub(r"\s*\n\s*", " ", text)


def normalize(text: str | None, strip_prefix: str | None = None) -> str:
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text)).translate(_QUOTES)
    t = join_lines(t)
    t = re.sub(r"\s+", " ", t).strip()
    if strip_prefix:
        t = re.sub(strip_prefix, "", t, count=1, flags=re.I).strip()
    t = t.casefold()
    t = re.sub(r"[\s.,;:!]+$", "", t)
    return t


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalize(text))
