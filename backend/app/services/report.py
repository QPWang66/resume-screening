"""One-page printable shortlist report. Pure rendering: no DB access."""
import json
from datetime import datetime, timezone
from html import escape

from app.models.candidate import Candidate
from app.models.session import ScreeningSession

_STYLE = """
body{font-family:Georgia,'Times New Roman',serif;color:#111;max-width:780px;margin:24px auto;padding:0 16px;line-height:1.4}
header{border-bottom:2px solid #111;padding-bottom:8px;margin-bottom:12px}
.brand{font-weight:700;letter-spacing:.04em;font-size:14px}
h1{margin:4px 0;font-size:24px}
.meta{font-size:13px;color:#444;margin:2px 0}
.banner{background:#f3f3f3;border:1px solid #bbb;padding:8px 10px;font-size:13px;margin:12px 0}
.cand{border:1px solid #bbb;border-radius:6px;padding:10px 12px;margin:10px 0;break-inside:avoid;page-break-inside:avoid}
.cand h2{margin:0;font-size:17px;display:flex;justify-content:space-between}
.liner{margin:4px 0;font-style:italic}
.cols{display:flex;gap:16px;font-size:13px}
.cols div{flex:1}
.cols h3{margin:6px 0 2px;font-size:12px;text-transform:uppercase;letter-spacing:.05em}
ul{margin:0;padding-left:18px}
.notes{font-size:13px;margin-top:6px}
footer{margin-top:20px;border-top:1px solid #bbb;padding-top:8px;font-size:12px;color:#444}
@media print{body{margin:0;max-width:none}.cand{break-inside:avoid;page-break-inside:avoid}}
"""


def _name(filename: str) -> str:
    for ext in (".pdf", ".docx"):
        if filename.lower().endswith(ext):
            return filename[: -len(ext)]
    return filename


def _top3(raw: str | None) -> list[str]:
    try:
        items = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [str(i) for i in items[:3]] if isinstance(items, list) else []


def _list(title: str, items: list[str]) -> str:
    if not items:
        return ""
    lis = "".join(f"<li>{escape(i)}</li>" for i in items)
    return f"<div><h3>{title}</h3><ul>{lis}</ul></div>"


def _entry(c: Candidate) -> str:
    score = f"{c.final_score:g}" if c.final_score is not None else "-"
    parts = [f'<section class="cand"><h2><span>{escape(_name(c.filename))}</span><span>{escape(score)}</span></h2>']
    if c.one_liner:
        parts.append(f'<p class="liner">{escape(c.one_liner)}</p>')
    cols = _list("Highlights", _top3(c.highlights_json)) + _list("Concerns", _top3(c.concerns_json))
    if cols:
        parts.append(f'<div class="cols">{cols}</div>')
    if c.notes:
        parts.append(f'<p class="notes"><strong>Notes:</strong> {escape(c.notes)}</p>')
    parts.append("</section>")
    return "".join(parts)


def _audit_line(candidates: list[Candidate]) -> str:
    stamps = []
    for c in candidates:
        if c.scored_model:
            s = f"{c.scored_model} · criteria v{c.scored_criteria_version}"
            if s not in stamps:
                stamps.append(s)
    return f'<p class="meta">Scored by {escape("; ".join(stamps))}</p>' if stamps else ""


def render_shortlist_html(session: ScreeningSession, candidates: list[Candidate]) -> str:
    # imported here: screening.py is a large router module, avoid import cycles at load
    from app.api.screening import _session_title

    ranked = sorted(candidates, key=lambda c: (c.final_score is None, -(c.final_score or 0)))
    shortlisted = [c for c in ranked if c.decision == "shortlist"]
    banner = ""
    if shortlisted:
        shown = shortlisted
    else:
        shown = [c for c in ranked if c.passed_dealbreakers and c.final_score is not None][: session.keep_count]
        if shown:
            banner = (f'<p class="banner">No one is shortlisted yet, so this shows the top {len(shown)} '
                      f'qualified candidates by score.</p>')
    body = "".join(_entry(c) for c in shown) or '<p class="meta">No candidates to show yet.</p>'
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    counts = f"{session.total_resumes} resumes · {session.qualified_count} qualified · {len(shortlisted)} shortlisted"
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(_session_title(session))} · Shortlist</title><style>{_STYLE}</style></head><body>"
        f'<header><div class="brand">Resume Screener</div><h1>{escape(_session_title(session))}</h1>'
        f'<p class="meta">Generated {today}</p><p class="meta">{escape(counts)}</p>'
        f"{_audit_line(shown)}</header>{banner}{body}"
        "<footer>AI-assisted triage. Final decisions were made by a person.</footer></body></html>"
    )
