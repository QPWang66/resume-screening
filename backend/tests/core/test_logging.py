import logging
import re

from app.core.logging import configure_logging, request_id_var


def _request_records(caplog):
    return [r for r in caplog.records if r.name == "app.request"]


def test_request_id_echoed_and_logged(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.request"):
        resp = client.get("/health", headers={"X-Request-ID": "abc"})
    assert resp.headers["X-Request-ID"] == "abc"
    records = _request_records(caplog)
    assert records
    assert all(r.request_id == "abc" for r in records)


def test_request_id_generated_when_absent(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.request"):
        resp = client.get("/health")
    rid = resp.headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{12}", rid)
    assert _request_records(caplog)[-1].request_id == rid


def test_request_id_resets_after_request(client):
    client.get("/health", headers={"X-Request-ID": "abc"})
    assert request_id_var.get() == "-"


def test_default_request_id_outside_request(caplog):
    configure_logging("INFO")
    with caplog.at_level(logging.INFO):
        logging.getLogger("x").info("hello")
    assert caplog.records[-1].request_id == "-"


def test_configure_logging_is_idempotent():
    configure_logging("INFO")
    before = len(logging.getLogger().handlers)
    configure_logging("DEBUG")
    assert len(logging.getLogger().handlers) == before
    assert logging.getLogger().level == logging.DEBUG
    configure_logging("INFO")


def test_valid_inbound_id_with_punctuation_is_kept(client):
    resp = client.get("/health", headers={"X-Request-ID": "a.b-c_D9"})
    assert resp.headers["X-Request-ID"] == "a.b-c_D9"


def test_malformed_inbound_ids_are_replaced(client):
    for bad in ("x" * 65, "\x1b[31m", "a b", "bad\nid"):
        resp = client.get("/health", headers={"X-Request-ID": bad})
        assert re.fullmatch(r"[0-9a-f]{12}", resp.headers["X-Request-ID"]), repr(bad)
