"""Blind screening: strip identifying details before the AI reads a resume."""
import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://\S+|www\.\S+|\b(?:linkedin|github)\.com/\S*", re.IGNORECASE)
_PHONE_RUN = re.compile(r"\+?[\d(][\d ().\-]*\d")
_YEAR = re.compile(r"(?:19|20)\d\d")
_DATE = re.compile(r"\d{1,2}[-./]\d{1,2}[-./](?:19|20)\d\d")
_NAME_WORD = re.compile(r"[A-Z][A-Za-z'’-]*")


def _phone_sub(m: re.Match) -> str:
    run = m.group(0)
    groups = re.findall(r"\d+", run)
    if sum(len(g) for g in groups) < 7:
        return run
    if all(len(g) == 4 and _YEAR.fullmatch(g) for g in groups) or _DATE.fullmatch(run):
        return run  # year ranges, dates
    has_sep = run.startswith("+") or len(groups) > 1
    if not has_sep and len(groups[0]) < 10:
        return run
    return "[PHONE]"


def _detect_name(text: str):
    """Return (name_line_span, words) for a plausible name on the first non-empty line."""
    m = re.search(r"^[ \t]*(\S[^\n]*?)[ \t]*$", text, re.MULTILINE)
    if not m:
        return None
    words = m.group(1).split()
    if not 2 <= len(words) <= 4:
        return None
    if not all(_NAME_WORD.fullmatch(w) for w in words):
        return None
    if all(w.isupper() for w in words):
        return None
    return m.span(1), words


def redact_pii(text: str) -> str:
    if not text:
        return text
    name_words: list[str] = []
    found = _detect_name(text)
    if found:
        (start, end), words = found
        text = text[:start] + "[NAME]" + text[end:]
        name_words = [w for w in words if len(w) >= 2]
    text = _EMAIL.sub("[EMAIL]", text)
    text = _URL.sub("[LINK]", text)
    text = _PHONE_RUN.sub(_phone_sub, text)
    for w in name_words:
        text = re.sub(rf"\b{re.escape(w)}\b", "[NAME]", text)
    return text
