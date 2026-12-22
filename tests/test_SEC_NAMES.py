"""SEC-NAMES: point-in-time company names from NSE's daily security list. No network, no real data."""
import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from data import ingest_sec_names as ing
from data import ist_clock
from data import sec_names as sn

IST = timezone(timedelta(hours=5, minutes=30))
D = date(2025, 3, 20)
LM = "Thu, 20 Mar 2025 12:20:39 GMT"
HEADER = "Symbol,Series,Security Name,Band,Remarks"
ROWS = ['ZOMATO,EQ, Zomato Limited ,No Band,"-"', 'XYZ,EQ,"XYZ Industries, Ltd",5,"-"', 'XYZ,BE,"XYZ Industries, Ltd",5,"-"']


def csv_text(*rows):
    return "\n".join([HEADER, *rows]) + "\n"


class Clock:
    def __init__(self):
        self.t, self.sleeps, self.requests = 0.0, [], []

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


class Resp:
    def __init__(self, status=200, text="", headers=None):
        self.status_code, self.content, self.headers = status, text.encode("utf-8"), {"Last-Modified": LM, **(headers or {})}


class Session:
    def __init__(self, clock, answer):
        self.clock, self.answer, self.urls, self.kw = clock, answer, [], []

    def get(self, url, **kw):
        self.urls.append(url)
        self.kw.append(kw)
        self.clock.requests.append(self.clock.t)
        r = self.answer(url)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def world(tmp_path, monkeypatch):
    lst, out = tmp_path / "sec_list", tmp_path / "out"
    lst.mkdir()
    out.mkdir()
    at(monkeypatch, 15, 0)
    return lst, out


def at(monkeypatch, hour, minute):
    utc = datetime(2025, 3, 21, hour, minute, tzinfo=IST).astimezone(timezone.utc)
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: utc)


def stored(lst, day, keys=(("ZOMATO", "EQ"), ("XYZ", "EQ"), ("XYZ", "BE")), lm="2025-03-20T12:20:39+00:00"):
    pd.DataFrame({"SYMBOL": [k[0] for k in keys], "SERIES": [k[1] for k in keys], "LAST_MODIFIED_UTC": lm}).to_parquet(lst / f"{day}.parquet")


def run(world, answer=None, days=(D,), **kw):
    lst, out = world
    clock = Clock()
    session = Session(clock, answer or (lambda url: Resp(text=csv_text(*ROWS))))
    for d in days:
        if not (lst / f"{d}.parquet").exists():
            stored(lst, d)
    rc = ing.run(out_dir=out, sec_list_dir=lst, session=session, clock=clock.monotonic, sleep=clock.sleep, **kw)
    return rc, session, clock


def manifest(out):
    return [json.loads(x) for x in (out / "_manifest.jsonl").read_text().splitlines()]


def test_names_are_stored_stripped_and_otherwise_as_served(world):
    assert run(world)[0] == 0
    out = pd.read_parquet(world[1] / f"{D}.parquet")
    assert list(out.columns) == ing.OUTPUT_COLS == ["SYMBOL", "SERIES", "SECURITY_NAME", "TRADE_DATE", "LAST_MODIFIED_UTC"]
    assert list(out["SECURITY_NAME"]) == ["Zomato Limited", "XYZ Industries, Ltd", "XYZ Industries, Ltd"]
    assert out["TRADE_DATE"].iloc[0] == pd.Timestamp(D) and out["LAST_MODIFIED_UTC"].iloc[0] == "2025-03-20T12:20:39+00:00"


def test_only_the_dates_that_sec_list_holds_are_requested(world):
    lst, out = world
    stored(lst, date(2025, 3, 22))                                     # a Saturday session
    _, session, _ = run(world)
    assert session.urls == [ing.build_url(D), ing.build_url(date(2025, 3, 22))]


def test_requests_are_at_least_three_seconds_apart_retries_included(world):
    assert ing.MIN_INTERVAL_S >= 3.0
    fails = {"n": 0}

    def flaky(url):
        fails["n"] += 1
        return Resp(status=503) if fails["n"] == 1 else Resp(text=csv_text(*ROWS))
    rc, _, clock = run(world, flaky, days=(D, D + timedelta(days=1)))
    assert rc == 0 and len(clock.requests) == 3
    assert min(b - a for a, b in zip(clock.requests, clock.requests[1:])) >= 3.0


@pytest.mark.parametrize("answer", [Resp(302, headers={"Location": "https://evil.example/x.csv"}),
                                    Resp(301, headers={"Location": "https://nsearchives.nseindia.com/other.csv"})])
def test_a_redirect_is_never_followed(world, answer):
    rc, session, _ = run(world, lambda url: answer)
    assert rc == 1 and len(session.urls) == 1 and session.kw[0]["allow_redirects"] is False
    assert not (world[1] / f"{D}.parquet").exists() and "redirect" in manifest(world[1])[0]["error"]


@pytest.mark.parametrize("url", ["https://nsearchives.nseindia.com.evil.example/x", "http://nsearchives.nseindia.com/x",
                                 "https://www.nseindia.com/x", "https://user@evil.example/x"])
def test_any_other_host_is_refused_before_a_request(url):
    with pytest.raises(ing.HostRefused):
        ing.check_url(url)


@pytest.mark.parametrize("hour, minute, refused", [(20, 29, False), (20, 30, True), (22, 59, True), (23, 0, False)])
def test_it_refuses_to_start_in_the_quiet_window(world, monkeypatch, hour, minute, refused):
    at(monkeypatch, hour, minute)
    rc, session, _ = run(world)
    assert (rc, len(session.urls)) == ((3, 0) if refused else (0, 1))


def test_it_stops_cleanly_when_the_window_opens_between_dates(world, monkeypatch):
    def answer(url):
        at(monkeypatch, 20, 30)
        return Resp(text=csv_text(*ROWS))
    rc, session, _ = run(world, answer, days=(D, D + timedelta(days=1)))
    assert rc == 3 and len(session.urls) == 1 and (world[1] / f"{D}.parquet").exists()


def test_a_rerun_skips_the_dates_already_stored(world):
    run(world)
    rc, session, _ = run(world, days=(D, D + timedelta(days=1)))
    assert rc == 0 and session.urls == [ing.build_url(D + timedelta(days=1))]


@pytest.mark.parametrize("keys", [(("ZOMATO", "EQ"), ("XYZ", "EQ")), (("ZOMATO", "EQ"), ("XYZ", "EQ"), ("XYZ", "BE"), ("NEW", "EQ"))])
def test_a_file_whose_securities_differ_from_sec_list_fails_the_date(world, keys):
    stored(world[0], D, keys=keys)
    assert run(world)[0] == 1
    assert not (world[1] / f"{D}.parquet").exists() and "sec_list" in manifest(world[1])[0]["error"]


def test_a_file_produced_on_another_day_fails_the_date(world):
    stored(world[0], D, lm="2025-03-19T12:00:00+00:00")
    assert run(world)[0] == 1 and "Last-Modified" in manifest(world[1])[0]["error"]


def test_a_later_touch_on_the_same_day_is_accepted(world):
    stored(world[0], D, lm="2025-03-20T11:00:00+00:00")
    assert run(world)[0] == 0


def test_five_failures_in_a_row_stop_the_run(world):
    rc, session, _ = run(world, lambda url: Resp(status=404), days=tuple(D + timedelta(days=i) for i in range(9)))
    assert rc == 1 and len(session.urls) == 5


def test_start_and_end_limit_the_dates(world):
    days = tuple(D + timedelta(days=i) for i in range(4))
    _, session, _ = run(world, days=days, start=days[1], end=days[2])
    assert session.urls == [ing.build_url(days[1]), ing.build_url(days[2])]


def test_one_security_with_two_names_on_a_day_is_rejected(world):
    rows = ['ZOMATO,EQ,Zomato Limited,No Band,"-"', 'XYZ,EQ,A Ltd,5,"-"', 'XYZ,EQ,B Ltd,5,"-"', 'XYZ,BE,A Ltd,5,"-"']
    assert run(world, lambda url: Resp(text=csv_text(*rows)))[0] == 1


# ------------------------------------------------------------------------------------------------ spans and lookup
S = [pd.Timestamp(x) for x in ("2025-03-17", "2025-03-18", "2025-03-19", "2025-03-20", "2025-03-21", "2025-03-24")]


def day_rows(*entries):
    return pd.DataFrame([(s, series, n, S[i]) for i, s, series, n in entries], columns=["SYMBOL", "SERIES", "SECURITY_NAME", "TRADE_DATE"])


def spans(rows, symbol):
    out = sn.build_names_pit(rows, S)
    return [(r.SECURITY_NAME, r.valid_from, r.valid_to) for r in out[out["SYMBOL"] == symbol].itertuples()]


def test_a_rename_closes_one_span_and_opens_the_next():
    rows = day_rows((0, "Z", "EQ", "Zomato Limited"), (1, "Z", "EQ", "Zomato Limited"), (2, "Z", "EQ", "Eternal Limited"))
    assert spans(rows, "Z") == [("Zomato Limited", S[0], S[1]), ("Eternal Limited", S[2], S[2])]


def test_a_missing_session_is_a_gap_and_a_reappearing_symbol_opens_a_new_span():
    rows = day_rows((0, "A", "EQ", "A Ltd"), (1, "A", "EQ", "A Ltd"), (3, "A", "EQ", "A Ltd"), (2, "B", "EQ", "B Ltd"))
    assert spans(rows, "A") == [("A Ltd", S[0], S[1]), ("A Ltd", S[3], S[3])]
    assert sn.name_at(sn.build_names_pit(rows, S), "A", S[2]) is None


def test_a_weekend_inside_a_span_is_covered():
    rows = day_rows((4, "A", "EQ", "A Ltd"), (5, "A", "EQ", "A Ltd"))
    assert sn.name_at(sn.build_names_pit(rows, S), "A", "2025-03-22") == "A Ltd"


def test_name_at_on_the_boundaries_and_outside():
    names = sn.build_names_pit(day_rows((1, "Z", "EQ", "Old"), (2, "Z", "EQ", "Old"), (3, "Z", "EQ", "New")), S)
    assert [sn.name_at(names, "Z", S[i]) for i in range(5)] == [None, "Old", "Old", "New", None]    # never today's name
    assert sn.name_at(names, "NOPE", S[1]) is None


def test_before_the_first_file_there_is_no_name():
    names = pd.DataFrame({"SYMBOL": ["Z"], "SECURITY_NAME": ["N"], "valid_from": [pd.Timestamp("2019-01-01")], "valid_to": [pd.Timestamp("2020-06-01")]})
    assert sn.name_at(names, "Z", "2019-12-29") is None and sn.name_at(names, "Z", "2019-12-30") == "N"


def test_two_series_with_different_names_take_eq_and_without_eq_are_unknown():
    rows = day_rows((0, "A", "BE", "Other"), (0, "A", "EQ", "Main"), (0, "B", "BE", "One"), (0, "B", "BZ", "Two"))
    names = sn.build_names_pit(rows, S)
    assert sn.name_at(names, "A", S[0]) == "Main" and sn.name_at(names, "B", S[0]) is None


def test_renames_and_coverage_report():
    names = sn.build_names_pit(day_rows((0, "Z", "EQ", "Old"), (1, "Z", "EQ", "New"), (0, "A", "EQ", "A"), (2, "A", "EQ", "A")), S)
    assert sn.renames(names) == [("Z", "Old", "New", S[1])]                    # a gap with the same name is not a rename
    assert sn.coverage(names, {2019: {"Z"}, 2024: {"Z"}, 2025: {"Z", "A", "MISSING", "Q"}}) == {2024: (0, 1), 2025: (2, 4)}


def test_a_symbol_change_is_found_as_a_rename_when_the_entity_table_links_it():
    rows = day_rows((0, "ZOMATO", "EQ", "Zomato Limited"), (1, "ZOMATO", "EQ", "Zomato Limited"), (2, "ETERNAL", "EQ", "Eternal Limited"))
    names = sn.build_names_pit(rows, S)
    entities = pd.DataFrame({"entity_id": ["NSE:INE1", "NSE:INE1"], "symbol": ["ZOMATO", "ETERNAL"],
                             "valid_from": [S[0], S[2]], "valid_to": [S[2], pd.NaT]})
    assert sn.renames(names) == []                                                # two symbols: nothing to link them without the table
    assert sn.renames(names, entities) == [("ZOMATO -> ETERNAL", "Zomato Limited", "Eternal Limited", S[2])]
    assert sn.name_at(names, "ETERNAL", S[1]) is None                             # the new ticker had no name before it existed


def test_in_the_window_it_refuses_to_start_even_with_nothing_to_fetch_and_writes_nothing(tmp_path, monkeypatch):
    at(monkeypatch, 21, 0)
    (tmp_path / "sec_list").mkdir()
    assert ing.run(out_dir=tmp_path / "new", sec_list_dir=tmp_path / "sec_list", session=None) == 3
    assert not (tmp_path / "new").exists()


def test_a_trading_day_without_a_sec_list_file_is_a_gap_not_a_bridge(tmp_path):
    for name in ("names", "sec_list", "bhavcopy"):
        (tmp_path / name).mkdir()
    days = [date(2020, 4, 15), date(2020, 4, 16), date(2020, 4, 17)]                 # 16 April traded, but no list was stored
    for d in days:
        (tmp_path / "bhavcopy" / f"{d}.parquet").touch()
    for d in (days[0], days[2]):
        (tmp_path / "sec_list" / f"{d}.parquet").touch()
        pd.DataFrame({"SYMBOL": ["X"], "SERIES": ["EQ"], "SECURITY_NAME": ["X Ltd"], "TRADE_DATE": [pd.Timestamp(d)]}).to_parquet(
            tmp_path / "names" / f"{d}.parquet")
    names = sn.load_names_pit(tmp_path / "names", tmp_path / "sec_list", calendar_dirs=[tmp_path / "bhavcopy"])
    assert len(names) == 2 and sn.name_at(names, "X", days[1]) is None and sn.name_at(names, "X", days[2]) == "X Ltd"
    assert sn.renames(names) == []


def test_symbol_and_isin_links_report_each_rename_once():
    days = [date(2024, 1, d) for d in (1, 2, 3, 4, 5)]
    rows = pd.DataFrame([{"SYMBOL": s, "SERIES": "EQ", "SECURITY_NAME": n, "TRADE_DATE": d}
                         for d, s, n in zip(days, ["X", "X", "X", "Y", "Y"], ["A Ltd", "A Ltd", "B Ltd", "C Ltd", "C Ltd"])])
    names = sn.build_names_pit(rows, days)
    entities = pd.DataFrame({"entity_id": ["NSE:INE1", "NSE:INE2", "NSE:INE2"], "symbol": ["X", "X", "Y"],     # ISIN changes on 2 January,
                             "valid_from": pd.to_datetime([days[0], days[1], days[3]]),                        # inside the first name's span
                             "valid_to": pd.to_datetime([days[1], days[3], None])})
    assert [r[:3] for r in sn.renames(names, entities)] == [("X", "A Ltd", "B Ltd"), ("X -> Y", "B Ltd", "C Ltd")]


def test_content_failures_do_not_stop_the_run_and_failed_dates_go_last(world):
    days = tuple(D + timedelta(days=i) for i in range(8))
    blank = lambda url: Resp(text=csv_text("ZOMATO,EQ,,5,-", *ROWS[1:]))
    bad = {ing.build_url(d) for d in days[:6]}
    rc, session, _ = run(world, lambda url: blank(url) if url in bad else Resp(text=csv_text(*ROWS)), days=days)
    assert rc == 1 and len(session.urls) == 8 and (world[1] / f"{days[7]}.parquet").exists()
    later = D + timedelta(days=8)
    rc, session, _ = run(world, lambda url: blank(url) if url in bad else Resp(text=csv_text(*ROWS)), days=(*days, later))
    assert rc == 1 and session.urls[0] == ing.build_url(later) and len(session.urls) == 7


def test_the_exit_code_stays_1_while_an_earlier_date_is_still_failed(world):
    days = (D, D + timedelta(days=1))
    run(world, lambda url: Resp(status=404) if url == ing.build_url(D) else Resp(text=csv_text(*ROWS)), days=days)
    stored(world[0], D + timedelta(days=2))
    clock = Clock()
    assert ing.run(out_dir=world[1], sec_list_dir=world[0], start=days[1], session=Session(clock, lambda url: Resp(text=csv_text(*ROWS))),
                   clock=clock.monotonic, sleep=clock.sleep) == 1


@pytest.mark.parametrize("body", ["<html><body>Access Denied</body></html>", "\ufeff  \r\n<!DOCTYPE html>\n", "Please try again later\n", ""])
def test_five_replies_that_are_not_a_security_list_stop_the_run(world, body):
    rc, session, _ = run(world, lambda url: Resp(text=body), days=tuple(D + timedelta(days=i) for i in range(9)))
    assert rc == 1 and len(session.urls) == 5 and not list(world[1].glob("*.parquet"))


def test_five_lists_with_a_blank_name_do_not_stop_the_run(world):
    rc, session, _ = run(world, lambda url: Resp(text=csv_text("ZOMATO,EQ,,5,-", *ROWS[1:])), days=tuple(D + timedelta(days=i) for i in range(9)))
    assert rc == 1 and len(session.urls) == 9


def test_a_ticker_change_after_an_isin_split_inside_the_name_span_is_still_linked():
    days = [date(2024, 1, d) for d in (1, 2, 3, 4)]
    rows = pd.DataFrame([{"SYMBOL": s, "SERIES": "EQ", "SECURITY_NAME": n, "TRADE_DATE": d}
                         for d, s, n in zip(days, ["X", "X", "Y", "Y"], ["A Ltd", "A Ltd", "B Ltd", "B Ltd"])])
    entities = pd.DataFrame({"entity_id": ["NSE:INE1", "NSE:INE2", "NSE:INE2"], "symbol": ["X", "X", "Y"],
                             "valid_from": pd.to_datetime([days[0], days[1], days[2]]), "valid_to": pd.to_datetime([days[1], days[2], None])})
    assert [r[:3] for r in sn.renames(sn.build_names_pit(rows, days), entities)] == [("X -> Y", "A Ltd", "B Ltd")]


# -------------------------------------------------------------------------------------------------- follow-up: a blank security name
def _many(blank=1, total=200):
    return csv_text(*[f"S{k},EQ,{'' if k < blank else f'Name {k} Ltd'},5,-" for k in range(total)])


def test_a_blank_name_is_stored_as_missing_logged_and_the_day_is_kept():
    said = []
    sink = ing.logger.add(said.append, level="WARNING")
    frame = ing.parse_names(_many(blank=2).encode(), D, LM)                      # exactly 1%: kept
    ing.logger.remove(sink)
    assert len(frame) == 200 and frame["SECURITY_NAME"].isna().sum() == 2 and not (frame["SECURITY_NAME"] == "").any()
    assert any("S0" in m and "S1" in m for m in said)


def test_more_than_one_percent_blank_names_refuse_the_day():
    with pytest.raises(ValueError, match="blank security name"):
        ing.parse_names(_many(blank=3).encode(), D, LM)


def test_a_blank_and_a_name_for_the_same_security_are_still_two_names():
    body = _many(blank=0) + "S5,EQ,,5,-\n"
    with pytest.raises(ValueError):
        ing.parse_names(body.encode(), D, LM)


@pytest.mark.parametrize("missing", [None, float("nan"), ""])
def test_readers_skip_a_missing_name(missing):
    days = [date(2024, 1, d) for d in (1, 2, 3)]
    rows = pd.DataFrame([{"SYMBOL": "X", "SERIES": "EQ", "SECURITY_NAME": n, "TRADE_DATE": d} for d, n in zip(days, ["A Ltd", missing, "A Ltd"])]
                        + [{"SYMBOL": "X", "SERIES": "BE", "SECURITY_NAME": "Other Ltd", "TRADE_DATE": days[1]}])
    names = sn.build_names_pit(rows, days)
    assert list(names["SECURITY_NAME"]) == ["A Ltd", "A Ltd"] and sn.name_at(names, "X", days[1]) is None     # not filled, not from another series
    assert sn.renames(names) == []
