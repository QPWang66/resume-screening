"""Detect AI evidence quotes that do not appear in the resume text."""

import re

_TRANSLATE = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        # Bullet glyphs become spaces so a quote may run across a bullet
        "\u2022": " ",
        "\u25aa": " ",
        "\u25e6": " ",
        "\u00b7": " ",
        "\u2023": " ",
        "\u2043": " ",
        "\u25cf": " ",
    }
)
_HYPHEN_BREAK = re.compile(r"-[ \t]*\r?\n[ \t]*")
_ELLIPSIS = re.compile(r"\.\.\.|\u2026")
_MIN_LEN = 12
_ABSENCE_PREFIXES = ("no ", "not ", "none", "n/a")
_ABSENCE_PHRASES = ("not mentioned", "no evidence", "no explicit", "not specified", "not stated")


def _normalise(text: str) -> str:
    text = text.translate(_TRANSLATE)
    text = _HYPHEN_BREAK.sub("", text)
    return re.sub(r"\s+", " ", text).lower().strip()


def _states_absence(needle: str) -> bool:
    """A quote like "No explicit evidence of X" describes a gap; it is not a quote."""
    return needle.startswith(_ABSENCE_PREFIXES) or any(p in needle for p in _ABSENCE_PHRASES)


def _squash(text: str) -> str:
    """PDF extraction adds/drops spaces anywhere, so compare with all whitespace removed."""
    return re.sub(r"\s+", "", text)


def _is_verified(quote: str, haystack: str) -> bool:
    """haystack must already be whitespace-squashed (see unverified_quotes)."""
    if _states_absence(_normalise(quote)):
        return True
    for fragment in _ELLIPSIS.split(quote):
        needle = _normalise(fragment)
        if len(needle) >= _MIN_LEN and _squash(needle) not in haystack:
            return False
    return True


def unverified_quotes(resume_text: str | None, category_scores: object) -> list[str]:
    if not resume_text or not isinstance(category_scores, dict):
        return []
    haystack = _squash(_normalise(resume_text))
    flagged: list[str] = []
    for entry in category_scores.values():
        if not isinstance(entry, dict):
            continue
        evidence = entry.get("evidence")
        quotes = [evidence] if isinstance(evidence, str) else evidence
        if not isinstance(quotes, list):
            continue
        for quote in quotes:
            if isinstance(quote, str) and not _is_verified(quote, haystack):
                flagged.append(quote)
    return flagged
