DRAFT = {"human_readable": "Must know Python.", "structured": {"must_have": ["python"]}}
REFINED = {
    "human_readable": "Must know Python and SQL.",
    "structured": {"must_have": ["python", "sql"]},
    "changes_made": "Added SQL",
}


def test_start_then_refine_criteria(client, fake_llm):
    fake = fake_llm([DRAFT, REFINED])
    r = client.post(
        "/api/screening/start",
        json={"job_description": "Backend developer", "keep_count": 5, "hr_notes": "remote ok"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["criteria_human_readable"] == "Must know Python."
    assert body["criteria_json"] == {"must_have": ["python"]}
    assert "Backend developer" in fake.calls[0]["user"] and "remote ok" in fake.calls[0]["user"]

    sid = body["id"]
    r = client.post(f"/api/screening/{sid}/criteria/refine", json={"feedback": "Add SQL"})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "criteria_human_readable": "Must know Python and SQL.",
        "criteria_json": {"must_have": ["python", "sql"]},
        "changes_made": "Added SQL",
        "needs_reprocess": False,  # was silently dropped by the response model
    }
    assert "CURRENT REQUEST: Add SQL" in fake.calls[1]["user"]
    assert '"python"' in fake.calls[1]["user"]  # the current criteria are sent for editing
    results = client.get(f"/api/screening/{sid}/results").json()["session"]
    assert (results["total_input_tokens"], results["total_output_tokens"]) == (20, 10)


def test_refine_needs_feedback_or_pasted_criteria(client, db, make_session):
    sid = make_session(db)
    assert client.post(f"/api/screening/{sid}/criteria/refine", json={}).status_code == 422


def test_refine_while_screening_runs_is_409(client, db, make_session):
    sid = make_session(db, status="queued")
    r = client.post(f"/api/screening/{sid}/criteria/refine", json={"feedback": "Add SQL"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Cannot refine criteria while screening is running"


def test_refine_unknown_session_is_404(client):
    assert client.post("/api/screening/nope/criteria/refine", json={"feedback": "x"}).status_code == 404


def test_criteria_without_human_readable_is_retried_then_rejected(client, fake_llm):
    fake = fake_llm([{"structured": {}}, {"structured": {}}])
    r = client.post("/api/screening/start", json={"job_description": "Backend developer", "keep_count": 5})
    assert r.status_code == 502
    assert r.json()["detail"] == "Criteria generation failed: The AI returned an unusable answer. Try again."
    assert len(fake.calls) == 2


def test_unusable_reply_never_reaches_logs_even_via_tracebacks(client, fake_llm, caplog):
    import logging

    sentinel = "SENTINEL-RAW-OUTPUT"
    bad = {"structured": {"note": sentinel}}  # valid JSON, but no human_readable
    fake_llm([bad, bad])
    caplog.set_level(logging.DEBUG)
    r = client.post("/api/screening/start", json={"job_description": "Backend developer", "keep_count": 5})
    assert r.status_code == 502
    assert sentinel not in r.text

    fmt = logging.Formatter("%(name)s %(levelname)s %(message)s")
    logged = "\n".join(fmt.format(rec) for rec in caplog.records)  # includes exception tracebacks
    assert "Failed to generate criteria: LLMBadOutput" in logged  # the failure is logged, by type
    assert sentinel not in logged
