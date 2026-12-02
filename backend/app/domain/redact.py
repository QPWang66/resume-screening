"""Blind screening: strip identifying details before the AI reads a resume."""

import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://\S+|www\.\S+|\b(?:linkedin|github)\.com/\S*", re.IGNORECASE)
_PHONE_RUN = re.compile(r"\+?[\d(][\d ().\-]*\d")
_YEAR = re.compile(r"(?:19|20)\d\d")
_DATE = re.compile(r"\d{1,2}[-./]\d{1,2}[-./](?:19|20)\d\d")
_ISO_DATE = re.compile(r"(?:19|20)\d\d[-./]\d{1,2}(?:[-./]\d{1,2})?(?!\d)")
_IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
_NAME_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['’.-])*")  # noqa: RUF001
_TITLE = re.compile(r"^(?:Dr|Mr|Mrs|Ms|Mx|Prof)\.?\s+", re.IGNORECASE)
_LINE = re.compile(r"^[ \t]*(\S[^\n]*?)[ \t]*$", re.MULTILINE)
_PARTICLES = {
    "van",
    "von",
    "der",
    "den",
    "de",
    "da",
    "di",
    "du",
    "del",
    "della",
    "la",
    "le",
    "bin",
    "binti",
    "al",
    "el",
    "y",
}
_STOP = set(
    [
        "resume",
        "résumé",
        "curriculum",
        "vitae",
        "cv",
        "summary",
        "profile",
        "professional",
        "experience",
        "education",
        "skills",
        "objective",
        "contact",
        "career",
        "work",
        "history",
        "references",
        "projects",
        "certifications",
        "about",
        "me",
        "engineer",
        "developer",
        "manager",
        "analyst",
        "designer",
        "consultant",
        "intern",
        "senior",
        "junior",
        "lead",
        "software",
        "data",
    ]
)


def _phone_sub(m: re.Match[str]) -> str:
    run = m.group(0)
    groups = re.findall(r"\d+", run)
    if sum(len(g) for g in groups) < 7:
        return run
    if all(len(g) == 4 and _YEAR.fullmatch(g) for g in groups) or _DATE.fullmatch(run):
        return run  # year ranges, dates
    if _IPV4.fullmatch(run) or not re.search(r"\d", _ISO_DATE.sub("", run)):
        return run  # IPs, ISO dates and year-month ranges
    has_sep = run.startswith("+") or len(groups) > 1
    if not has_sep and len(groups[0]) < 10:
        return run
    return "[PHONE]"


def _name_words(line: str) -> list[str] | None:
    """Return the name words if this line looks like a person's name, else None."""
    line = re.split(r"[|·]", line)[0].split(",")[0].strip()
    line = _TITLE.sub("", line)
    words = line.split()
    if not 2 <= len(words) <= 5 or any(c.isdigit() for c in line):
        return None
    names = []
    for i, w in enumerate(words):
        if w in _PARTICLES and 0 < i < len(words) - 1:
            continue
        if not _NAME_WORD.fullmatch(w) or not w[0].isupper():
            return None
        if w.strip(".").lower() in _STOP:
            return None
        names.append(w.strip("."))
    return [w for w in names if len(w) >= 2] or None


def _detect_name(text: str) -> tuple[tuple[int, int], list[str]] | None:
    """Return (name_line_span, words) from the first 3 non-empty lines."""
    for _, m in zip(range(3), _LINE.finditer(text), strict=False):
        words = _name_words(m.group(1))
        if words:
            return m.span(1), words
    return None


def redact_pii(text: str) -> str:
    if not text:
        return text
    name_words: list[str] = []
    found = _detect_name(text)
    if found:
        (start, end), words = found
        text = text[:start] + "[NAME]" + text[end:]
        name_words = words
    text = _EMAIL.sub("[EMAIL]", text)
    text = _URL.sub("[LINK]", text)
    text = _PHONE_RUN.sub(_phone_sub, text)
    for w in name_words:
        forms = {w, w.upper()} | ({w.capitalize()} if w.isupper() else set())
        alt = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
        text = re.sub(rf"(?<![^\W_])(?:{alt})(?![^\W_])", "[NAME]", text)
    return text
