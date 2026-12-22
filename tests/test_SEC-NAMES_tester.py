"""SEC-NAMES TESTER: window edges, retries, encodings, stale stamps, ISIN changes and a crawl that must not wedge. No network, no real data."""
import json
from datetime import date, timedelta

import pandas as pd
import pytest

from data import ingest_sec_names as ing
from data import sec_names as sn
from kg.entities import build_entities
from tests.test_SEC_NAMES import D, ROWS, Clock, Resp, Session, at, csv_text, run, stored, world  # noqa: F401


@pytest.mark.parametrize("hour, minute, refused", [(20, 29, False), (20, 30, True), (22, 59, True), (23, 0, False)])
def test_the_window_is_closed_at_2030_and_open_again_at_2300(world, monkeypatch, hour, minute, refused):
    at(monkeypatch, hour, minute)
    rc, session, _ = run(world)
    assert (rc, len(session.urls)) == ((ing.EXIT_WINDOW, 0) if refused else (ing.EXIT_OK, 1))


def test_the_window_opening_during_a_retry_stops_without_a_second_request_or_a_file(world, monkeypatch):
    def down_then_late(url):
        at(monkeypatch, 20, 31)
        return Resp(status=503)
    rc, session, _ = run(world, down_then_late)
    assert rc == ing.EXIT_WINDOW and len(session.urls) == 1 and not list(world[1].glob("*.parquet"))


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_server_that_stays_down_is_asked_three_times_and_the_date_fails(world, status):
    rc, session, clock = run(world, lambda url: Resp(status=status))
    gaps = [b - a for a, b in zip(clock.requests, clock.requests[1:])]
    assert rc == ing.EXIT_FAILED and len(session.urls) == 3 and min(gaps) >= 3.0
    assert not list(world[1].glob("*.parquet"))


@pytest.mark.parametrize("status", [403, 404])
def test_a_client_error_is_not_retried(world, status):
    rc, session, _ = run(world, lambda url: Resp(status=status))
    assert rc == ing.EXIT_FAILED and len(session.urls) == 1


def test_a_cp1252_name_is_kept_and_no_case_is_folded(world):
    resp = Resp(text="")
    resp.content = csv_text("ZOMATO,EQ,Caf\u00e9 \u2013 lower Ltd,5,-", *ROWS[1:]).encode("cp1252")
    assert run(world, lambda url: resp)[0] == 0
    assert pd.read_parquet(world[1] / f"{D}.parquet").SECURITY_NAME.iloc[0] == "Caf\u00e9 \u2013 lower Ltd"


def test_the_last_modified_day_is_compared_in_ist_not_utc(world):
    stored(world[0], D, lm="2025-03-20T19:00:00+00:00")                       # 21 March in IST; the served stamp is 20 March
    assert run(world)[0] == ing.EXIT_FAILED


def _rows(name_by_day, symbol="X"):
    return pd.DataFrame([{"SYMBOL": symbol, "SERIES": "EQ", "SECURITY_NAME": n, "TRADE_DATE": d} for d, n in name_by_day.items()])


@pytest.mark.xfail(strict=True, reason="SEC-NAMES TESTER F2: the entity table is keyed by ISIN, so a rename after an ISIN change is lost")
def test_a_rename_after_a_face_value_split_is_still_reported():
    days = [date(2024, 1, d) for d in (1, 2, 3, 4, 5)]
    names = sn.build_names_pit(_rows(dict(zip(days, ["Old Ltd"] * 3 + ["New Ltd"] * 2))), days)
    entities = build_entities([("INE000X01001", "X", "2024-01-01", "2024-01-02"), ("INE000X01019", "X", "2024-01-03", "2024-01-05")])
    assert [r[:3] for r in sn.renames(names)] == [("X", "Old Ltd", "New Ltd")]           # found without the table
    assert [r[:3] for r in sn.renames(names, entities)] == [("X", "Old Ltd", "New Ltd")]


@pytest.mark.xfail(strict=True, reason="SEC-NAMES TESTER F3: five dates that always fail are retried first on every rerun and stop it there for good")
def test_five_dates_that_always_fail_do_not_block_the_later_dates_for_ever(world):
    days = tuple(D + timedelta(days=i) for i in range(7))
    bad = {ing.build_url(d) for d in days[:5]}
    answer = lambda url: Resp(text=csv_text("ZOMATO,EQ,,5,-", *ROWS[1:]) if url in bad else csv_text(*ROWS))
    for _ in range(3):
        run(world, answer, days=days)
    assert (world[1] / f"{days[5]}.parquet").exists()
