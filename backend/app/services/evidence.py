"""Detect AI evidence quotes that do not appear in the resume text."""
import re

_TRANSLATE = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-",
})
_HYPHEN_BREAK = re.compile(r"-[ \t]*\r?\n[ \t]*")
_MIN_LEN = 12


def _normalise(text: str) -> str:
    text = text.translate(_TRANSLATE)
    text = _HYPHEN_BREAK.sub("", text)
    return re.sub(r"\s+", " ", text).lower().strip()


def unverified_quotes(resume_text, category_scores) -> list[str]:
    if not resume_text or not isinstance(category_scores, dict):
        return []
    haystack = _normalise(resume_text)
    flagged: list[str] = []
    for entry in category_scores.values():
        if not isinstance(entry, dict):
            continue
        evidence = entry.get("evidence")
        quotes = [evidence] if isinstance(evidence, str) else evidence
        if not isinstance(quotes, list):
            continue
        for quote in quotes:
            if not isinstance(quote, str):
                continue
            needle = _normalise(quote)
            if len(needle) >= _MIN_LEN and needle not in haystack:
                flagged.append(quote)
    return flagged
