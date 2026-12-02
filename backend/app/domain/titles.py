import re

_ROLE_PATTERN = re.compile(
    r"\b(?:seeking|hiring|looking for)\s+an?\s+(.{3,60}?)\s+(?:to|who|for|with|that)\b", re.I
)
_GENERIC_HEADINGS = {
    "job summary",
    "job description",
    "about the role",
    "about us",
    "overview",
    "summary",
    "role",
}


def session_title(title: str | None, job_description: str) -> str:
    """Title the user typed, else the role named in the JD, else its first meaningful line."""
    if title and title.strip():
        return title.strip()
    # ponytail: regex heuristic; misses unusual phrasing, which is why the form has a title field
    match = _ROLE_PATTERN.search(job_description)
    if match:
        return match.group(1).strip()
    lines = [ln.strip() for ln in job_description.splitlines() if ln.strip()]
    first = next((ln for ln in lines if ln.lower().rstrip(":") not in _GENERIC_HEADINGS), "Untitled role")
    return first[:80]
