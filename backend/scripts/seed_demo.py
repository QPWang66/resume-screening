"""Seed one finished demo screening, so the UI can be explored without an API key.

Run from backend/:  python -m scripts.seed_demo

Writes to the configured DATABASE_URL (the database the app uses), after bringing it to the
latest schema. Every candidate is fictional and every score was written by hand: no model is
called. Running it again does nothing once the demo screening exists.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlmodel import select

from app.core.config import Settings
from app.db.engine import make_engine, session_scope
from app.db.migrate import upgrade_database
from app.db.tables import Candidate, ScreeningSession
from app.domain.dedupe import text_fingerprint
from app.domain.enums import Decision, SessionStatus

DEMO_TITLE = "Senior Data Engineer"
# The audit stamp says plainly that no model produced these scores
DEMO_STAMP = "demo:hand-written"

JOB_DESCRIPTION = """Senior Data Engineer

We are hiring a Senior Data Engineer to own the batch and streaming pipelines behind our
analytics platform. You will design data models, run Airflow in production, and help the
analysts trust the numbers.

Requirements:
- 4+ years building production data pipelines
- Strong SQL and Python
- Experience with a cloud data warehouse (BigQuery, Snowflake or Redshift)

Nice to have: Spark, dbt, Kafka, mentoring junior engineers."""

CRITERIA_TEXT = """📋 Must Have
- 4+ years building production data pipelines
- Strong SQL and Python

⭐ Highly Valued (70%)
- Orchestration in production (Airflow or similar)
- Cloud data warehouse experience

📌 Nice to Have (30%)
- Spark or streaming (Kafka)
- dbt and data modelling"""

CRITERIA: dict[str, Any] = {
    "version": 2,
    "categories": [
        {
            "id": "dealbreakers",
            "display_name": "Must Have",
            "emoji": "📋",
            "weight": None,
            "is_dealbreaker": True,
            "items": [
                {"text": "4+ years building production data pipelines", "key": "pipeline_years"},
                {"text": "Strong SQL and Python", "key": "sql_python"},
            ],
        },
        {
            "id": "highly_valued",
            "display_name": "Highly Valued",
            "emoji": "⭐",
            "weight": 0.7,
            "is_dealbreaker": False,
            "items": [
                {"text": "Orchestration in production (Airflow or similar)", "key": "orchestration"},
                {"text": "Cloud data warehouse experience", "key": "warehouse"},
            ],
        },
        {
            "id": "nice_to_have",
            "display_name": "Nice to Have",
            "emoji": "📌",
            "weight": 0.3,
            "is_dealbreaker": False,
            "items": [
                {"text": "Spark or streaming (Kafka)", "key": "spark_streaming"},
                {"text": "dbt and data modelling", "key": "dbt"},
            ],
        },
    ],
}

INSIGHTS: dict[str, Any] = {
    "summary": (
        "A strong top of the pool: four of six candidates clear the must-haves, and two have run "
        "Airflow and a cloud warehouse in production. The rest are early in their careers."
    ),
    "common_gaps": ["Streaming (Kafka)", "dbt", "Production on-call"],
    "standouts": [
        "Ada Example: led a warehouse migration with measured cost savings",
        "Carmen Example: owns streaming ingestion end to end",
    ],
}


def _category(score: int, confidence: str, evidence: list[str], notes: str) -> dict[str, Any]:
    return {"score": score, "confidence": confidence, "evidence": evidence, "notes": notes}


# (filename, resume text, score fields, reviewer decision, reviewer notes)
CANDIDATES: list[tuple[str, str, dict[str, Any], Decision | None, str | None]] = [
    (
        "ada_example_resume.pdf",
        """Ada Example
Senior Data Engineer, Sample Analytics Co. (2019 to present)
- Led the migration of 40 Airflow DAGs from cron to Airflow 2 on Kubernetes.
- Moved the warehouse from Redshift to BigQuery, cutting query costs by 35%.
- Wrote the dbt models behind the finance dashboards.
Data Engineer, Example Retail Ltd. (2016 to 2019)
- Built Python and SQL batch pipelines loading 2 TB a day.
Skills: Python, SQL, Airflow, BigQuery, Redshift, dbt, Spark""",
        {
            "passed_dealbreakers": True,
            "final_score": 88,
            "one_liner": "Eight years of production pipelines, with a measured warehouse migration.",
            "category_scores": {
                "dealbreakers": _category(
                    95,
                    "high",
                    ["Built Python and SQL batch pipelines loading 2 TB a day."],
                    "Long, specific pipeline history.",
                ),
                "highly_valued": _category(
                    90,
                    "high",
                    ["Moved the warehouse from Redshift to BigQuery, cutting query costs by 35%."],
                    "Airflow and two warehouses in production, with outcomes.",
                ),
                "nice_to_have": _category(
                    70,
                    "medium",
                    ["Wrote the dbt models behind the finance dashboards."],
                    "dbt shown; Spark listed only as a skill.",
                ),
            },
            "strengths": ["Led an Airflow migration of 40 DAGs", "Cut warehouse query costs by 35%"],
            "concerns": ["No streaming experience shown"],
            "highlights": ["Redshift to BigQuery migration"],
        },
        Decision.SHORTLIST,
        "Strong. Ask about team size on the migration.",
    ),
    (
        "carmen_example_cv.pdf",
        """Carmen Example
Data Engineer, Sample Logistics (2020 to present)
- Owns Kafka ingestion for 300 delivery events per second into Snowflake.
- Runs the team's Airflow deployment and its on-call rota.
Analytics Engineer, Example Media (2018 to 2020)
- Rebuilt reporting tables in SQL; wrote Python data-quality checks.
Skills: Python, SQL, Kafka, Snowflake, Airflow""",
        {
            "passed_dealbreakers": True,
            "final_score": 79,
            "one_liner": "Streaming and orchestration owner; slightly short on modelling depth.",
            "category_scores": {
                "dealbreakers": _category(
                    80,
                    "high",
                    ["Rebuilt reporting tables in SQL; wrote Python data-quality checks."],
                    "Six years, mostly pipeline work.",
                ),
                "highly_valued": _category(
                    80,
                    "high",
                    ["Runs the team's Airflow deployment and its on-call rota."],
                    "Airflow and Snowflake in production.",
                ),
                "nice_to_have": _category(
                    75,
                    "high",
                    ["Owns Kafka ingestion for 300 delivery events per second into Snowflake."],
                    "Real streaming work; no dbt.",
                ),
            },
            "strengths": ["Production Kafka ingestion", "Runs Airflow and on-call"],
            "concerns": ["No dbt or formal data modelling"],
            "highlights": ["Owns streaming ingestion end to end"],
        },
        Decision.SHORTLIST,
        None,
    ),
    (
        "dev_sample_resume.pdf",
        """Dev Sample
Data Engineer, Example Health Trust (2019 to present)
- Maintains nightly SQL Server to Snowflake loads written in Python.
- Added tests and alerting to 12 existing pipelines.
Junior Developer, Sample Software (2017 to 2019)
Skills: Python, SQL, Snowflake, Azure Data Factory""",
        {
            "passed_dealbreakers": True,
            "final_score": 66,
            "one_liner": "Solid pipeline maintainer; little evidence of design ownership.",
            "category_scores": {
                "dealbreakers": _category(
                    70,
                    "medium",
                    ["Maintains nightly SQL Server to Snowflake loads written in Python."],
                    "Meets the bar; mostly maintenance.",
                ),
                "highly_valued": _category(
                    62,
                    "medium",
                    ["Added tests and alerting to 12 existing pipelines."],
                    "Snowflake yes; orchestration via Data Factory, not Airflow.",
                ),
                "nice_to_have": _category(30, "low", [], "No Spark, streaming or dbt mentioned."),
            },
            "strengths": ["Improved reliability of existing pipelines"],
            "concerns": ["No evidence of designing pipelines from scratch"],
            "highlights": [],
        },
        Decision.MAYBE,
        None,
    ),
    (
        "ben_sample_cv.pdf",
        """Ben Sample
Data Engineer, Example Bank (2020 to present)
- Wrote Python ETL jobs feeding the risk team's Redshift cluster.
- Tuned slow SQL reports.
Graduate Analyst, Sample Insurance (2019 to 2020)
Skills: Python, SQL, Redshift, Spark (coursework)""",
        {
            "passed_dealbreakers": True,
            "final_score": 57,
            "one_liner": "Meets the must-haves on paper; claims outpace the evidence.",
            "category_scores": {
                "dealbreakers": _category(
                    60,
                    "medium",
                    ["Wrote Python ETL jobs feeding the risk team's Redshift cluster."],
                    "Meets the bar; ETL jobs rather than pipeline design.",
                ),
                "highly_valued": _category(
                    55,
                    "low",
                    # Not in the resume text: the candidate view flags it as unverified
                    ["Designed the bank's Airflow platform."],
                    "Warehouse yes; orchestration unclear.",
                ),
                "nice_to_have": _category(35, "low", [], "Spark from coursework only."),
            },
            "strengths": ["Redshift experience"],
            "concerns": ["Orchestration experience not shown", "Spark only from coursework"],
            "highlights": [],
        },
        None,
        None,
    ),
    (
        "eli_example_resume.pdf",
        """Eli Example
Business Intelligence Analyst, Sample Foods (2021 to present)
- Builds Tableau dashboards on top of the sales warehouse.
- Writes SQL for monthly reporting.
Skills: SQL, Tableau, Excel""",
        {
            "passed_dealbreakers": False,
            "rejection_reason": "Lacks production pipeline experience and Python",
            "final_score": 38,
            "one_liner": "Analyst profile; strong SQL but no pipeline engineering.",
            "category_scores": {
                "dealbreakers": _category(
                    25, "high", ["Writes SQL for monthly reporting."], "No pipelines, no Python."
                ),
                "highly_valued": _category(40, "medium", [], "Uses a warehouse; doesn't build one."),
                "nice_to_have": _category(10, "high", [], "None shown."),
            },
            "strengths": ["Reporting SQL"],
            "concerns": ["No pipeline or Python experience"],
            "highlights": [],
        },
        Decision.REJECT,
        None,
    ),
    (
        "fay_sample_cv.pdf",
        """Fay Sample
Recent graduate, BSc Computer Science (2025)
- Final-year project: a Python scraper loading job ads into SQLite.
Skills: Python, SQL, Git""",
        {
            "passed_dealbreakers": False,
            "rejection_reason": "Lacks 4+ years of production pipeline experience",
            "final_score": 22,
            "one_liner": "Promising graduate; far from the seniority this role needs.",
            "category_scores": {
                "dealbreakers": _category(
                    15,
                    "high",
                    ["Final-year project: a Python scraper loading job ads into SQLite."],
                    "No professional experience.",
                ),
                "highly_valued": _category(10, "high", [], "None shown."),
                "nice_to_have": _category(5, "high", [], "None shown."),
            },
            "strengths": ["Python and SQL basics"],
            "concerns": ["No professional data engineering experience"],
            "highlights": [],
        },
        None,
        None,
    ),
]


def seed(engine: Engine) -> str | None:
    """Add the demo screening; returns its id, or None if a screening with that title exists."""
    with session_scope(engine) as db:
        if db.exec(select(ScreeningSession).where(ScreeningSession.title == DEMO_TITLE)).first():
            return None

        started = datetime.now(UTC) - timedelta(minutes=5)
        session = ScreeningSession(
            title=DEMO_TITLE,
            job_description=JOB_DESCRIPTION,
            keep_count=3,
            criteria_human_readable=CRITERIA_TEXT,
            criteria=CRITERIA,
            status=SessionStatus.COMPLETED,
            insights=INSIGHTS,
            created_at=started,
            criteria_locked_at=started,
        )
        db.add(session)
        for i, (filename, text, scores, decision, notes) in enumerate(CANDIDATES):
            db.add(
                Candidate(
                    session_id=session.id,
                    filename=filename,
                    original_text=text,
                    text_hash=text_fingerprint(text),
                    parsed_at=started + timedelta(seconds=i),
                    processed_at=started + timedelta(minutes=1, seconds=i),
                    scored_model=DEMO_STAMP,
                    scored_criteria_version=session.criteria_version,
                    decision=decision,
                    notes=notes,
                    **scores,
                )
            )
        session.total_resumes = session.processed_count = len(CANDIDATES)
        session.qualified_count = sum(1 for c in CANDIDATES if c[2]["passed_dealbreakers"])
        db.commit()
        return session.id


def main() -> int:
    settings = Settings()
    engine = make_engine(settings.DATABASE_URL)
    try:
        upgrade_database(engine)
        session_id = seed(engine)
    finally:
        engine.dispose()
    if session_id is None:
        print(f'A "{DEMO_TITLE}" screening already exists; nothing to do.')
    else:
        print(f'Added the "{DEMO_TITLE}" demo screening ({len(CANDIDATES)} candidates).')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
