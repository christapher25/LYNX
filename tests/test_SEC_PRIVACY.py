"""Privacy: no full visitor address in any access log. The application's own line holds method, path and status; uvicorn's access log (address,
and the query string) is off, both from `python -m api.server` and when uvicorn is started by hand."""
import logging
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from loguru import logger

import api.main as api_main
from api import server
from tests.test_R23_2b_rate_limits import bearer, make, world  # noqa: F401 - world is a fixture

pytestmark = pytest.mark.usefixtures("trust_test_key")

ROOT = Path(__file__).resolve().parents[1]
ADDRESSES = ("203.0.113.77", "198.51.100.23", "2001:db8:77::5")


def test_the_server_starts_with_uvicorns_access_log_off():
    assert server.OPTIONS["access_log"] is False
    assert uvicorn.Config("api.main:app", **server.OPTIONS).access_log is False


def test_creating_the_app_turns_the_access_log_off_however_uvicorn_was_started():
    access = logging.getLogger("uvicorn.access")
    access.disabled = False
    api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], limiter=None)
    assert access.disabled


def test_no_address_and_no_query_reaches_the_application_log(world):  # noqa: F811
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        app, *_ = make(world, ip_per_window=3)
        for address in ADDRESSES:
            c = TestClient(app, client=(address, 4000))
            for headers in (bearer(), {}, {"X-Forwarded-For": "198.51.100.23"}):
                c.get("/v1/lite/summary?secret=abc", headers=headers)
            c.get("/nope", headers={"X-Forwarded-For": address})
    finally:
        logger.remove(sink)
    text = "".join(lines)
    assert "api GET /v1/lite/summary -> 200" in text and "-> 429" in text
    for needle in (*ADDRESSES, "secret=abc"):
        assert needle not in text, needle


def test_the_purge_schedule_is_a_draft_that_schedules_nothing():
    doc = (ROOT / "docs" / "security" / "PURGE_SCHEDULE.md").read_text(encoding="utf-8")
    assert "DRAFT" in doc.splitlines()[0]
    assert "python -m api.privacy.userstore purge --log-dir" in doc and "No task is scheduled and nothing is purged" in doc
