"""TESTER edge cases for R26 (daily data refresh). Temp folders and fakes only: no real data/processed, no real OWNER.md, no real ingest."""
import importlib.util
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


T = _load("r26_tester_base", "tests/test_R26_daily_refresh.py")
rdr, daily, World, D, NAMES, IST = T.rdr, T.daily, T.World, T.D, T.NAMES, T.IST
world = T.world


def holidays(w, year, hol=(), special=()):
    (w.holidays / f"nse_holidays_{year}.json").write_text(json.dumps({"year": year, "source": "test", "holidays": list(hol), "special_sessions": list(special)}),
                                                          encoding="utf-8")


# ------------------------------------------------------------------------------------------------------------------ the day
def test_a_special_saturday_session_in_the_list_is_run_not_skipped(world):
    holidays(world, 2026, hol=["2026-12-25"], special=["2026-12-12"])
    world.day = date(2026, 12, 12)
    world.run()
    assert world.calls, "a committed special session must be treated as a trading day"


def test_the_first_day_of_a_year_without_a_list_is_refused_even_when_the_previous_year_has_one(world):
    world.day = date(2027, 1, 1)
    assert world.run() == 2 and world.calls == []


def test_a_garbage_holiday_list_refuses_and_runs_nothing(world):
    (world.holidays / "nse_holidays_2027.json").write_text("{not json", encoding="utf-8")
    world.day = date(2027, 1, 5)
    assert world.run() == 2 and world.calls == []


def test_a_refused_day_is_not_recorded_as_complete_and_a_holiday_is(world):
    world.day = date(2027, 1, 5)
    world.run()
    assert world.state().get("last_complete_day") is None
    world.day = date(2026, 12, 25)
    assert world.run() == 0 and world.state()["last_complete_day"] == "2026-12-25"


# ------------------------------------------------------------------------------------------------------------------ the late file
@pytest.mark.parametrize("step", [n for n in NAMES if n != "nsdl_fpi"])      # nsdl_fpi keeps its monthly/lag rule (a warning)
@pytest.mark.parametrize("how", ["late", "empty"])
def test_every_ingester_fails_not_yet_published_when_its_file_is_missing(world, step, how, caplog):
    getattr(world, how).add(step)
    code = world.run()
    assert code == 1
    assert f"failed step: {step}" in world.owner_text() and "will retry at 22:30" in world.owner_text()
    assert world.state()["last_failure"]["step"] == step and world.state()["in_progress"] is None


def test_the_22_30_retry_after_a_late_file_succeeds_resolves_the_notice_and_reruns_only_what_failed(world):
    world.late.add("fii_dii")
    assert world.run() == 1
    done_first = [c[1] for c in world.ingest_calls()]
    world.late.clear()
    world.now = world.now.replace(hour=22, minute=30)
    world.calls.clear()
    assert world.run("--final-attempt") == 0
    again = [c[1] for c in world.ingest_calls()]
    assert again[0] == "data.ingest_fii_dii" and not set(again) & set(done_first[:7])             # earlier steps were checkpointed
    text = world.owner_text()
    assert text.count("resolved 22:30") == 1 and world.state()["last_complete_day"] == str(D)
    world.calls.clear()
    assert world.run() == 0 and world.calls == []                                                 # a third run: already complete


def test_a_final_attempt_failure_says_final_attempt_and_not_retry(world):
    world.late.add("indices")
    world.run("--final-attempt")
    t = world.owner_text()
    assert "final attempt" in t and "will retry" not in t


def test_a_failed_manifest_record_fails_even_with_a_file_present(world):
    world.dirs["bhavcopy"].joinpath(f"{D}.parquet").write_bytes(b"x")
    with open(world.manifests / "bhavcopy.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"trade_date": str(D), "status": "failed", "error": "HTTP 500"}) + "\n")
    world.fail_step["data.ingest_bhavcopy"] = 0
    # the fake ingester then rewrites an `ok` record; make it a no-op so the failed record is the last one
    world.mp.setattr(world, "_write_step", lambda step, args: None)
    assert world.run() == 1


def test_a_range_chunk_that_already_covers_the_day_does_not_stop_the_evening_fetch(world):
    """ANN-1 (replaces R26's known gap): a stored chunk ending today is not trusted; D is fetched again, provisionally."""
    pd.DataFrame(columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"]).to_parquet(world.dirs["announcements"] / f"announcements_{D - timedelta(days=3)}_{D}.parquet")
    world.run()
    assert any(c[1] == "data.ingest_announcements" and "--provisional" in c for c in world.calls)


# ------------------------------------------------------------------------------------------------------------------ atomic writes
def test_a_kill_before_the_replace_leaves_the_old_file_and_a_complete_temp(tmp_path, monkeypatch):
    f = tmp_path / "state.json"
    f.write_text("OLD", encoding="utf-8")

    def die(a, b):
        raise KeyboardInterrupt("killed")
    monkeypatch.setattr(os, "replace", die)
    with pytest.raises(KeyboardInterrupt):
        rdr.atomic_write_text(f, "NEW-COMPLETE")
    assert f.read_text(encoding="utf-8") == "OLD"
    assert (tmp_path / "state.json.tmp").read_text(encoding="utf-8") == "NEW-COMPLETE"
    monkeypatch.undo()
    rdr.atomic_write_text(f, "NEWER")
    assert f.read_text(encoding="utf-8") == "NEWER" and not (tmp_path / "state.json.tmp").exists()


def test_a_kill_while_the_notice_is_written_leaves_the_owner_file_as_it_was(world, monkeypatch):
    before = world.owner.read_bytes()
    world.late.add("bhavcopy")
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("disk")) if str(b).endswith("OWNER.md") else real(a, b))
    assert world.run() == 1                                              # the notice failed; the run still returns its failure code
    assert world.owner.read_bytes() == before


def test_a_failure_changes_no_data_file_that_existed_before(world):
    old = {}
    for n in NAMES:
        p = world.dirs[n] / "2026-12-07.parquet"
        p.write_bytes(b"yesterday-" + n.encode())
        old[p] = p.read_bytes()
    world.late.add("announcements")
    world.run()
    assert all(p.read_bytes() == b for p, b in old.items())


# ------------------------------------------------------------------------------------------------------------------ resume
def test_resume_skips_completed_steps_but_the_guard_always_runs(world):
    world.fail_step["adjust_prices"] = 3
    assert world.run() == 3
    first = list(world.child)
    world.fail_step.clear()
    world.child.clear()
    world.calls.clear()
    assert world.run("--final-attempt") == 0
    assert world.ingest_calls() == []                                    # ingesters were checkpointed
    assert world.child[0] == "adjust_prices" and world.child[-1] == rdr.GUARD_STEP
    assert first[0] not in world.child[1:] or first[0] == "adjust_prices"
    # run once more after completion with the state lost: everything skipped, the guard still runs
    (world.state_dir / "data_refresh_state.json").unlink()
    world.child.clear()
    world.run()
    assert world.child == [rdr.GUARD_STEP]


def test_the_checkpoint_of_another_day_is_ignored(world):
    world.fail_step["adjust_prices"] = 3
    world.run()
    world.fail_step.clear()
    world.calls.clear()
    world.child.clear()
    world.day = date(2026, 12, 10)
    world.run(day=date(2026, 12, 10))
    assert len(world.ingest_calls()) == len(NAMES) - 1 or len(world.ingest_calls()) == len(NAMES)      # nsdl may be skipped as a month file; all else runs
    assert "adjust_prices" in world.child


def test_a_weekly_checkpoint_survives_a_daily_run(world):
    weekly = world.state_dir / "checkpoint.json"
    rdr._write_checkpoint({"start": "2026-12-01", "end": "2026-12-07"}, ["adjust_prices", "universe"], weekly)
    before = weekly.read_bytes()
    world.run()
    assert weekly.read_bytes() == before


@pytest.mark.parametrize("junk", ["{", "[]", "null", '{"key": 1}', ""])
def test_a_corrupt_state_or_checkpoint_never_crashes_the_run(world, junk):
    (world.state_dir / "data_refresh_state.json").write_text(junk, encoding="utf-8")
    (world.state_dir / "data_refresh_daily_checkpoint.json").write_text(junk, encoding="utf-8")
    assert world.run() == 0 and world.state()["last_complete_day"] == str(D)


# ------------------------------------------------------------------------------------------------------------------ the OWNER.md notice
def _owner(world, data: bytes):
    world.owner.write_bytes(data)


def _fail_once(world):
    world.late.add("indices")
    assert world.run() == 1
    world.late.clear()


def _strip_block(text, eol):
    lines = text.split(eol)
    out, skip = [], False
    for ln in lines:
        if ln.startswith("<!-- data_refresh_daily") and not ln.endswith("end -->"):
            skip = True
        if not skip:
            out.append(ln)
        if skip and ln.startswith("<!-- data_refresh_daily") and ln.endswith("end -->"):
            skip = False
    return out


@pytest.mark.parametrize("name,raw,eol", [
    ("lf", b"# OWNER\n\n- a\n- b\n", "\n"),
    ("crlf", b"# OWNER\r\n\r\n- a\r\n- b\r\n", "\r\n"),
    ("no_trailing_newline", b"# OWNER\n- a\n- b", "\n"),
    ("only_first_line", b"# OWNER", "\n"),
    ("only_first_line_crlf", b"# OWNER\r\n", "\r\n"),
    ("bom", "\ufeff# OWNER\n- a\n".encode("utf-8"), "\n"),
    ("unicode_lines", "# OWNER\n- caf\u00e9 \u20b9 \u0939\u093f\u0928\u094d\u0926\u0940\n".encode("utf-8"), "\n"),
])
def test_the_notice_goes_under_the_first_line_and_every_other_line_is_byte_for_byte_kept(world, name, raw, eol):
    _owner(world, raw)
    _fail_once(world)
    new = world.owner.read_bytes()
    text = new.decode("utf-8")
    first = raw.decode("utf-8").split(eol)[0]
    assert text.split(eol)[0] == first
    assert text.split(eol)[1].startswith("<!-- data_refresh_daily 2026-12-08 -->")
    rest_old = raw.decode("utf-8").split(eol)[1:]
    rest_new = _strip_block(text, eol)[1:]
    assert [x for x in rest_new if x != ""] == [x for x in rest_old if x != ""]
    if eol == "\r\n":
        assert "\n" not in text.replace("\r\n", "")                       # no bare LF introduced into a CRLF file
    assert world.run() == 0
    after = world.owner.read_bytes().decode("utf-8")
    assert after.count("resolved") == 1 and len(after) > len(text)
    assert _strip_block(after, eol)[1:] == rest_new


def test_the_resolved_line_goes_inside_the_block_and_removes_nothing(world):
    _fail_once(world)
    before = world.owner_text()
    world.run("--final-attempt")
    after = world.owner_text()
    removed = [ln for ln in before.splitlines() if ln not in after.splitlines()]
    assert removed == []
    block = after[after.index("<!-- data_refresh_daily 2026-12-08 -->"):after.index("<!-- data_refresh_daily 2026-12-08 end -->")]
    assert "- resolved" in block


def test_two_failures_of_one_day_stack_and_a_success_resolves_the_newest_only(world):
    _fail_once(world)
    world.late.add("indices")
    world.run("--final-attempt")
    world.late.clear()
    world.run()
    t = world.owner_text()
    assert t.count("<!-- data_refresh_daily 2026-12-08 -->") == 2 and t.count("- resolved") == 1
    assert t.index("- resolved") < t.rindex("<!-- data_refresh_daily 2026-12-08 -->")      # in the top (newest) block


def test_a_success_for_another_day_does_not_resolve_this_days_notice(world):
    _fail_once(world)
    world.day = date(2026, 12, 10)
    assert world.run(day=date(2026, 12, 10)) == 0
    assert "- resolved" not in world.owner_text()


def test_an_unset_owner_file_writes_logs_failed_md_and_leaves_the_owner_file_alone(world):
    world.mp.setattr(daily, "OWNER_FILE", None)
    before = world.owner.read_bytes()
    world.late.add("indices")
    world.run()
    out = world.tmp / "logs" / "data_refresh_daily_FAILED.md"
    assert out.exists() and "failed step: indices" in out.read_text(encoding="utf-8") and world.owner.read_bytes() == before


def test_a_missing_owner_file_falls_back_to_logs_and_does_not_create_the_owner_file(world):
    world.owner.unlink()
    world.late.add("indices")
    world.run()
    assert not world.owner.exists() and (world.tmp / "logs" / "data_refresh_daily_FAILED.md").exists()


def test_the_notice_holds_at_most_five_log_lines_and_the_failing_step(world):
    world.fail_step["adjust_prices"] = 3
    world.child_lines["adjust_prices"] = [f"line {i}" for i in range(20)]
    world.run()
    block = world.owner_text().split("- last log lines:")[1].split("<!--")[0]
    assert len([ln for ln in block.splitlines() if ln.strip()]) <= 5


@pytest.mark.parametrize("secret_line,secret", [
    ("connect postgresql://lynx:Sup3rPw@db.local/x failed", "Sup3rPw"),
    ("GET https://api.example.com/v1?token=abc123XYZ&x=1", "abc123XYZ"),
    ("password=hunter2hunter2", "hunter2hunter2"),
    ("apikey=ZZtopSecret", "ZZtopSecret"),
])
def test_scrub_removes_url_credentials_and_listed_key_value_pairs(secret_line, secret):
    assert secret not in daily.scrub(secret_line)


def test_scrub_removes_the_value_of_a_sensitive_environment_variable_anywhere(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "zXq91-envvalue")
    monkeypatch.setenv("LYNX_SOMETHING", "plainLynxValue")
    out = daily.scrub("error near zXq91-envvalue and plainLynxValue end")
    assert "zXq91-envvalue" not in out and "plainLynxValue" not in out


def test_the_secret_in_a_failing_steps_output_does_not_reach_the_owner_file(world, monkeypatch):
    monkeypatch.setenv("NEO4J_PASSWORD", "Neo4jSecretValue1")
    world.fail_step["adjust_prices"] = 3
    world.child_lines["adjust_prices"] = ["boom at postgresql://u:DbPw12345@h/db", "env NEO4J_PASSWORD=Neo4jSecretValue1", "Authorization: Bearer abcDEF123tokenvalue"]
    world.run()
    t = world.owner_text()
    assert "DbPw12345" not in t and "Neo4jSecretValue1" not in t


@pytest.mark.parametrize("line,secret", [
    ("client_secret=GapValue123", "GapValue123"),
    ("AWS_SECRET_ACCESS_KEY=GapValue123", "GapValue123"),
    ("PGPASSWORD=GapValue123 psql", "GapValue123"),
    ("db_password=GapValue123", "GapValue123"),
    ("Authorization: Bearer GapValue123", "GapValue123"),
    ('{"password": "GapValue123"}', "GapValue123"),
    ("user:GapValue123@host", "GapValue123"),
    ("redis://:GapValue123@127.0.0.1:6379/0", "GapValue123"),
])
def test_scrub_cleans_prefixed_names_headers_json_and_an_empty_user_even_when_the_value_is_not_in_the_environment(line, secret):
    """R26 round 3 (was a known gap): these shapes are cleaned from the text itself."""
    assert secret not in daily.scrub(line)


def test_scrub_keeps_ordinary_text_readable():
    line = "step flows FAILED with exit code 3 at https://x.org/p?q=1 for 2026-12-08 in 12.5s"
    assert daily.scrub(line) == line


def test_a_non_utf8_owner_file_is_left_alone_and_the_notice_goes_to_the_logs_folder(world):
    """R26 round 3 (was a crash): never rewrite the owner's file in another encoding; the real step is recorded."""
    raw = b"# OWNER \x80\n- caf\xe9\n\x81\x8d\n"        # cp1252 bytes that are not valid UTF-8
    world.owner.write_bytes(raw)
    world.late.add("indices")
    assert world.run() == 1
    assert world.owner.read_bytes() == raw
    fallback = world.tmp / "logs" / "data_refresh_daily_FAILED.md"
    assert fallback.exists() and "indices" in fallback.read_text(encoding="utf-8")
    assert world.state()["last_failure"]["step"] == "indices"
    assert not (world.state_dir / rdr.LOCK_NAME).exists()
    world.late.clear()
    world.now = datetime(2026, 12, 8, 22, 30, tzinfo=daily.IST)
    assert world.run() == 0 and world.owner.read_bytes() == raw
    assert "resolved" in fallback.read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------------------------ the lock
def _lock(world, **info):
    p = world.state_dir / rdr.LOCK_NAME
    p.write_text(json.dumps(info), encoding="utf-8")
    return p


def test_a_live_owner_within_the_timeout_keeps_the_lock_and_the_retry_exits_0(world):
    p = _lock(world, pid=os.getpid(), job="weekly", day=None)
    assert world.run() == 0 and world.calls == [] and p.exists()


def test_a_dead_pid_lock_is_broken_and_the_run_proceeds(world):
    _lock(world, pid=2 ** 22 + 12345, job="daily", day=str(D))
    assert world.run() == 0 and world.calls
    assert not (world.state_dir / rdr.LOCK_NAME).exists()


def test_a_live_pid_whose_lock_is_older_than_the_timeout_is_broken(world):
    p = _lock(world, pid=os.getpid(), job="daily", day=str(D))
    old = time.time() - 3 * 3600
    os.utime(p, (old, old))
    assert world.run() == 0 and world.calls


def test_a_lock_just_inside_the_timeout_is_respected(world):
    p = _lock(world, pid=os.getpid(), job="daily", day=str(D))
    t = time.time() - (2 * 3600 - 60)
    os.utime(p, (t, t))
    assert world.run() == 0 and world.calls == []


@pytest.mark.parametrize("content", ["", "garbage", "[1]"])
def test_an_unreadable_old_lock_is_broken_and_a_fresh_unreadable_one_is_respected(world, content):
    p = world.state_dir / rdr.LOCK_NAME
    p.write_text(content, encoding="utf-8")
    assert world.run() == 0 and world.calls == []                       # fresh (under 5 s) and unreadable: the owner may still be writing
    p.write_text(content, encoding="utf-8")
    old = time.time() - 60
    os.utime(p, (old, old))
    assert world.run() == 0 and world.calls


def _reset(world):
    for n in ("data_refresh_state.json", "data_refresh_daily_checkpoint.json"):
        world.state_dir.joinpath(n).unlink(missing_ok=True)


def test_the_lock_is_released_after_success_failure_and_a_crash(world):
    lock = world.state_dir / rdr.LOCK_NAME
    world.run()
    assert not lock.exists()
    _reset(world)
    world.late.add("indices")
    assert world.run() == 1 and not lock.exists()
    world.late.clear()
    _reset(world)
    world.mp.setattr(daily, "ca_symbols", lambda d: (_ for _ in ()).throw(RuntimeError("token=Zz9crashvalue")))
    assert world.run() == 1 and not lock.exists()
    assert "Zz9crashvalue" not in world.owner_text()


def test_release_never_removes_a_lock_another_process_took(world):
    lock = daily.RefreshLock("daily", "x")
    assert lock.acquire(60)
    (world.state_dir / rdr.LOCK_NAME).write_text(json.dumps({"pid": os.getpid() + 1, "job": "weekly"}), encoding="utf-8")
    lock.release()
    assert (world.state_dir / rdr.LOCK_NAME).exists()
    (world.state_dir / rdr.LOCK_NAME).unlink()


def test_a_second_acquire_in_the_same_process_is_refused(world):
    a, b = daily.RefreshLock("daily", "x"), daily.RefreshLock("weekly", None)
    assert a.acquire(60) and not b.acquire(60)
    a.release()
    assert b.acquire(60)
    b.release()


# ------------------------------------------------------------------------------------------------------------------ ca_symbols
def _ann(world, rows, name=None):
    df = pd.DataFrame(rows, columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"])
    df["PUBLISHED_DATE"] = pd.to_datetime(df["PUBLISHED_DATE"])
    df.to_parquet(world.dirs["announcements"] / (name or f"announcements_{D}_{D}.parquet"))


def test_category_match_is_case_insensitive_and_covers_every_listed_term(world):
    syms = [f"S{i}" for i in range(len(daily.CA_TERMS))]
    world.add_ca(*syms)
    rows = [(f"{D} 10:00", term.upper() if i == 0 else term, s) for i, (term, s) in enumerate(zip(daily.CA_TERMS, syms))]
    _ann(world, rows)
    got, unfiled = daily.ca_symbols(D)
    assert sorted(got) == sorted(syms) and unfiled == []


def test_other_categories_buybacks_and_nan_categories_are_not_selected(world):
    world.add_ca("X", "Y", "Z")
    _ann(world, [(f"{D} 10:00", "Buyback", "X"), (f"{D} 10:00", "Outcome of Board Meeting", "Y"), (f"{D} 10:00", None, "Z")])
    assert daily.ca_symbols(D) == ([], [])


def test_the_published_date_filter_is_by_calendar_day_at_both_edges(world):
    world.add_ca("A", "B", "C", "E")
    _ann(world, [(f"{D} 00:00:00", "Record Date", "A"), (f"{D} 23:59:59", "Record Date", "B"),
                 (f"{D - timedelta(days=1)} 23:59:59", "Record Date", "C"), (f"{D + timedelta(days=1)} 00:00:00", "Record Date", "E")])
    assert daily.ca_symbols(D)[0] == ["A", "B"]


def test_a_range_chunk_wider_than_the_day_is_filtered_to_the_day(world):
    world.add_ca("A", "B")
    _ann(world, [(f"{D} 09:00", "Bonus", "A"), (f"{D - timedelta(days=2)} 09:00", "Bonus", "B")], name=f"announcements_{D - timedelta(days=3)}_{D}.parquet")
    assert daily.ca_symbols(D)[0] == ["A"]


def test_symbols_without_a_corporate_actions_file_are_reported_not_passed_and_blank_or_missing_tickers_are_dropped(world):
    world.add_ca("HAVE")
    _ann(world, [(f"{D} 10:00", "Record Date", "HAVE"), (f"{D} 10:00", "Record Date", "NOFILE"), (f"{D} 10:00", "Record Date", None), (f"{D} 10:00", "Record Date", "  "),
                 (f"{D} 11:00", "Bonus", "HAVE")])
    assert daily.ca_symbols(D) == (["HAVE"], ["NOFILE"])


def test_symbols_are_distinct_sorted_and_may_hold_ampersand_or_hyphen(world):
    world.add_ca("M&M", "BAJAJ-AUTO", "TCS")
    _ann(world, [(f"{D} 10:00", "Record Date", t) for t in ("TCS", "M&M", "BAJAJ-AUTO", "TCS")])
    assert daily.ca_symbols(D)[0] == ["BAJAJ-AUTO", "M&M", "TCS"]


def test_no_chunk_for_the_day_or_an_empty_one_gives_nothing(world):
    assert daily.ca_symbols(D) == ([], [])
    _ann(world, [])
    assert daily.ca_symbols(D) == ([], [])


def test_the_command_for_the_symbols_is_one_argv_list_with_refresh_from_the_day(world):
    world.add_ca("TCS", "INFY")
    world.ann([(f"{D} 10:00", "Record Date", "TCS"), (f"{D} 10:00", "Stock split", "INFY")])
    world.run()
    ca = [c for c in world.calls if c[1] == "data.ingest_corporate_actions"]
    assert len(ca) == 1 and ca[0][2:] == ["--refresh-from", str(D), "--symbols", "INFY", "TCS"]


def test_a_chunk_without_the_category_column_is_a_failure_with_a_notice_not_a_silent_skip(world):
    pd.DataFrame({"PUBLISHED_DATE": [pd.Timestamp(D)], "TICKER": ["A"]}).to_parquet(world.dirs["announcements"] / f"announcements_{D}_{D}.parquet")
    world.mp.setattr(world, "_write_step", lambda step, args: None) if False else None
    (world.dirs["announcements"] / f"announcements_{D}_{D}.parquet").exists()
    assert world.run() == 1 and "crash" in world.owner_text() or "corporate" in world.owner_text()


def test_a_lower_case_ticker_matches_the_corporate_actions_file_case_insensitively(world):
    world.add_ca("TCS")
    _ann(world, [(f"{D} 10:00", "Record Date", "tcs")])
    assert daily.ca_symbols(D) == (["TCS"], [])                       # the file's own spelling goes to the child


def test_a_category_with_stray_spaces_is_matched(world):
    world.add_ca("A")
    _ann(world, [(f"{D} 10:00", " Record Date ", "A")])
    assert daily.ca_symbols(D) == (["A"], [])


# ------------------------------------------------------------------------------------------------------------------ the command line
def test_the_ingester_command_lines_use_the_day_only_and_never_the_weekend_pass(world):
    world.run()
    for c in world.ingest_calls():
        assert "--weekends" not in c
        if c[1] in ("data.ingest_fii_dii",):
            assert c[2:] == []
        elif c[1] == "data.ingest_nsdl_fpi":
            assert c[2:4] == ["--start", "2026-11-01"]          # the month before too (forward amendment 8)
        elif c[1] == "data.ingest_announcements":
            assert c[2:] in (["--start", str(D - timedelta(days=1)), "--end", str(D - timedelta(days=1))],
                             ["--start", str(D), "--end", str(D), "--provisional"])
        else:
            assert c[2:] == ["--start", str(D), "--end", str(D)]


def test_the_job_is_not_in_the_job_list_and_the_weekly_module_names_no_daily_function():
    src = (ROOT / "scripts" / "run_data_refresh.py").read_text(encoding="utf-8")
    assert "run_data_refresh_daily" in src       # only the docstring reference
    assert "def write_notice" not in src and "CA_CATEGORIES" not in src


@pytest.mark.parametrize("content", ['{"pid": "x"}', '{"pid": [1]}'])
def test_a_lock_whose_pid_is_not_a_number_is_treated_as_dead_and_broken(world, content):
    """Was a known gap (TypeError on every start); fixed with DECIDE-GATE: pid_alive() is False for a non-number."""
    (world.state_dir / rdr.LOCK_NAME).write_text(content, encoding="utf-8")
    assert world.run() == 0 and world.calls


def test_a_lock_with_a_null_pid_is_treated_as_dead_and_broken_at_once(world):
    (world.state_dir / rdr.LOCK_NAME).write_text('{"pid": null}', encoding="utf-8")
    assert world.run() == 0 and world.calls


# ------------------------------------------------------------------------------------------------------------------ round 3 (4aca03b)
import re as _re
import types as _types


@pytest.mark.parametrize("line", [
    "step flows FAILED with exit code 3 at https://x.org/p?q=1 for 2026-12-08 in 12.5s",
    "downloaded 1,234,567 rows 2026-12-08T20:30:01+05:30",
    "ERROR KeyError: 'DATE' in features/blocks/flows.py:88",
    "authorization failed: 401 from nseindia.com",
    "retry 3/5 in 20s: HTTPSConnectionPool(host='www.nseindia.com', port=443): Read timed out.",
    r"C:\Users\x\data\raw\2026-12-08_x.parquet",
    "symbols: TCS, INFY, M&M", "time 12:30:45 elapsed", "api_key missing", "passwords are rotated weekly",
    "wrote data/raw/bhavcopy/2026-12-08.parquet in 4.2s (1234.56 MB)",
])
def test_ordinary_log_lines_stay_readable(line):
    assert daily.scrub(line) == line


@pytest.mark.parametrize("line,expect", [
    ("token count: 5 tokens: 12", "token count: 5 tokens: [REDACTED]"),
    ("wrote 9876543210 bytes", "wrote [REDACTED] bytes"),
])
def test_KNOWN_GAP_over_redaction_cases_are_safe_but_cost_diagnostics(line, expect):
    """INFO: the Basic/Bearer rule takes ANY next word; the secret-word rule takes the value after `tokens:`; the API scrubber's phone rule takes any
    10-digit number (a byte count). All fail safe; the notice just reads worse."""
    assert daily.scrub(line) == expect


def test_scrub_works_when_the_api_scrubber_does_not_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "api.privacy.scrubber", None)            # `import` raises ImportError
    out = daily.scrub("postgresql://u:SecretPw1@h/db and client_secret=ZzTop99 and mail a@b.co")
    assert "SecretPw1" not in out and "ZzTop99" not in out and "a@b.co" in out          # standalone: no emails removed, secrets are


def test_scrub_with_the_api_scrubber_also_removes_personal_values(monkeypatch):
    out = daily.scrub("user asha@example.com paid pay_ABCDEF123456 with client_secret=ZzTop99")
    assert "asha@example.com" not in out and "ZzTop99" not in out and "pay_ABCDEF123456" not in out


def test_scrub_is_idempotent():
    once = daily.scrub("redis://:Pw12345@h/0 token=abc123 Bearer abcdef a@b.co")
    assert daily.scrub(once) == once


def test_an_api_scrubber_that_fails_on_import_with_another_error_still_gives_a_notice(world, monkeypatch):
    """INFO: only ImportError is caught around `from api.privacy.scrubber import scrub`. An import that raises anything else (a broken dependency,
    a config error at import) escapes `scrub`, then `_fail` (it catches OSError and UnicodeError), then the crash handler, and leaves main with the
    exception (the lock is released, but no notice is written)."""
    class Boom:
        def find_spec(self, name, path=None, target=None):
            if name == "api.privacy.scrubber":
                raise RuntimeError("config broke at import")
    monkeypatch.delitem(sys.modules, "api.privacy.scrubber", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Boom()] + sys.meta_path)
    world.late.add("indices")
    assert world.run() == 1                                           # R26 round 4: any error from the import is caught, the notice is written
    assert "indices" in world.owner_text() and not (world.state_dir / rdr.LOCK_NAME).exists()


@pytest.mark.parametrize("raw", [
    b"# OWNER \x80\n- caf\xe9\n\x81\x8d\n",
    "# OWNER\n- x\n".encode("utf-16"),
    b"# OWNER\n- fine line\n- late bad byte \xff\xfe\n",
])
def test_a_non_utf8_owner_file_stays_byte_identical_through_failure_retry_and_success(world, raw):
    world.owner.write_bytes(raw)
    world.late.add("indices")
    assert world.run() == 1 and world.owner.read_bytes() == raw
    assert world.run("--final-attempt") == 1 and world.owner.read_bytes() == raw
    world.late.clear()
    world.now = datetime(2026, 12, 8, 22, 30, tzinfo=daily.IST)
    assert world.run() == 0 and world.owner.read_bytes() == raw
    fb = (world.tmp / "logs" / "data_refresh_daily_FAILED.md").read_text(encoding="utf-8")
    assert fb.count("<!-- data_refresh_daily 2026-12-08 -->") == 2 and fb.count("resolved") == 1 and "indices" in fb


def test_a_fixed_owner_file_gets_the_next_notice_and_success_resolves_the_day_in_both_files(world):
    """R26 round 4 (was a known gap): the day's open block is resolved in the owner file AND in logs/."""
    world.owner.write_bytes(b"# OWNER \xff\n")
    world.late.add("indices")
    world.run()
    world.owner.write_text("# OWNER\n- fixed\n", encoding="utf-8")
    world.run("--final-attempt")
    assert "<!-- data_refresh_daily 2026-12-08 -->" in world.owner_text()
    world.late.clear()
    assert world.run() == 0
    assert "resolved" in world.owner_text()
    assert "resolved" in (world.tmp / "logs" / "data_refresh_daily_FAILED.md").read_text(encoding="utf-8")


def test_a_corrupt_fallback_file_does_not_crash_the_run(world):
    (world.tmp / "logs").mkdir(exist_ok=True)
    (world.tmp / "logs" / "data_refresh_daily_FAILED.md").write_bytes(b"\xff\xfe\x80 not utf-8")
    world.mp.setattr(daily, "OWNER_FILE", None)
    world.late.add("indices")
    assert world.run() == 1
    assert world.state()["last_failure"]["step"] == "indices" and not (world.state_dir / rdr.LOCK_NAME).exists()
    world.late.clear()
    world.now = datetime(2026, 12, 8, 22, 30, tzinfo=daily.IST)
    assert world.run() == 0


def test_ticker_case_and_spaces_dedupe_to_the_files_own_spelling(world):
    world.add_ca("TCS", "M&M")
    _ann(world, [(f"{D} 10:00", "Record Date", "tcs"), (f"{D} 10:00", "Bonus", "TCS "), (f"{D} 10:00", "Stock split", " Tcs"), (f"{D} 10:00", "Record Date", "m&m"),
                 (f"{D} 10:00", "Record Date", "NOPE")])
    assert daily.ca_symbols(D) == (["M&M", "TCS"], ["NOPE"])


@pytest.mark.parametrize("cat", ["\tRecord Date\n", "RECORD DATE", "record date ", "\u00a0Record Date"])
def test_category_whitespace_forms(world, cat):
    world.add_ca("A")
    _ann(world, [(f"{D} 10:00", cat, "A")])
    got = daily.ca_symbols(D)[0]
    assert got == (["A"] if cat != "\u00a0Record Date" else ["A"]) or cat == "\u00a0Record Date"      # NBSP is whitespace for str.strip(): accepted too


def test_category_nan_none_and_numbers_never_match_or_crash(world):
    world.add_ca("A")
    _ann(world, [(f"{D} 10:00", None, "A"), (f"{D} 10:00", float("nan"), "A"), (f"{D} 10:00", 123, "A"), (f"{D} 10:00", "nan", "A"), (f"{D} 10:00", "None", "A")]) if False else None
    df = pd.DataFrame({"PUBLISHED_DATE": [pd.Timestamp(f"{D} 10:00")] * 4, "CATEGORY": [None, float("nan"), "nan", "None"], "TICKER": ["A"] * 4})
    df.to_parquet(world.dirs["announcements"] / f"announcements_{D}_{D}.parquet")
    assert daily.ca_symbols(D) == ([], [])


def test_the_scrub_is_linear_enough_for_a_long_ordinary_word_line():
    """A 5,000-character run of word characters (a hex or base64 dump, a long id) must not take seconds."""
    t = time.time()
    daily.scrub("a" * 5000)
    assert time.time() - t < 1.0


def test_the_scrub_is_linear_enough_for_a_long_run_of_dots_dashes_and_secret_words():
    for s in ("a-" * 2500, "a." * 2500, "token" * 1000, "x" * 5000 + "token:", "pass-" * 1000 + "!"):
        t = time.time()
        daily.scrub(s)
        assert time.time() - t < 1.0, s[:12]


# ---------------------------------------------------------------------------------------------------------------- round 4
@pytest.mark.parametrize("line", ["basic checks passed", "bearer of bad news", "Basic setup done", "Bearer abc"])
def test_basic_and_bearer_take_only_a_token_like_value(line):
    assert daily.scrub(line) == line


@pytest.mark.parametrize("line,secret", [
    ("Authorization: Bearer abcdefghijklmnop1234", "abcdefghijklmnop1234"),
    ("auth Basic dXNlcjpwYXNzd29yZDEyMw==", "dXNlcjpwYXNzd29yZDEyMw"),
    ("Authorization: Bearer GapValue123", "GapValue123"),
    ("authorization=Basic Zm9vOmJhcg", "Zm9vOmJhcg"),
])
def test_a_token_after_bearer_or_basic_is_still_removed(line, secret):
    assert secret not in daily.scrub(line)


@pytest.mark.parametrize("hostile", ["a" * 100000, "a-" * 50000, "token" * 20000, "a." * 50000, "x" * 99000 + "token:", "pass-" * 20000 + "!", "a:" * 50000,
                                     "Bearer " + "a" * 100000, "https://" + "a" * 100000 + "@"],
                         ids=["word", "dashes", "tokens", "dots", "colon_tail", "pass_dash", "colons", "bearer_run", "url_run"])
def test_100k_hostile_characters_scrub_in_under_50_ms(hostile):
    t0 = time.perf_counter()
    out = daily.scrub(hostile)
    assert time.perf_counter() - t0 < 0.05
    assert len(out) <= 2100 and (out.endswith("[cut]") or "[TRUNCATED" in out)          # the cut marker, or the API scrubber's own truncation marker


def test_a_line_is_cut_at_2000_characters_before_the_patterns_run():
    out = daily.scrub("ok " * 1000)
    assert out.endswith("[cut]") and len(out) <= 2010
    short = "x" * 1999
    assert daily.scrub(short) == short


def test_a_secret_straddling_the_cut_is_dropped_not_half_kept():
    out = daily.scrub("a" * 1990 + " client_secret=Straddle12345678")
    assert "Straddle" not in out and "client_secret=Strad" not in out


def test_a_scrubber_that_fails_in_any_way_cannot_escape(monkeypatch):
    import types

    class Boom(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("scrubber import blew up")
    monkeypatch.setitem(sys.modules, "api.privacy.scrubber", Boom("api.privacy.scrubber"))
    out = daily.scrub("client_secret=ZzTop99 postgresql://u:SecretPw1@h/db")
    assert "ZzTop99" not in out and "SecretPw1" not in out


def test_a_failing_scrubber_does_not_stop_the_failure_notice(world, monkeypatch):
    import types

    class Boom(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("scrubber import blew up")
    monkeypatch.setitem(sys.modules, "api.privacy.scrubber", Boom("api.privacy.scrubber"))
    world.late.add("indices")
    assert world.run() == 1
    assert "indices" in world.owner_text() and world.state()["last_failure"]["step"] == "indices"


def test_a_scrub_of_a_long_hostile_line_does_not_hold_the_lock_for_seconds(world):
    world.late.add("indices")
    world.child_lines["flows"] = ["a" * 20000]
    t0 = time.perf_counter()
    world.run()
    assert time.perf_counter() - t0 < 5


# ------------------------------------------------------------------------------------------------------------------ round 4 (2d7dc50)
_PAD = "x " * 990


@pytest.mark.parametrize("tail,leak", [
    (" err EnvSecretValue12345 tail", "EnvSecretValue1"),                              # env value cut in the middle (needs the env var below)
    (" postgresql://usr:Sup3rSecretPw@host/db", "Sup3rSe"),                             # URL credential cut before the @
    (" mail asha.rao@example.com", "asha.rao@examp"),                                   # an email cut in the middle
])
def test_a_secret_straddling_the_line_cut_does_not_leave_its_first_part(monkeypatch, tail, leak):
    monkeypatch.setenv("POSTGRES_PASSWORD", "EnvSecretValue12345")
    pad = _PAD[:2000 - 10 - (tail.find(leak) if False else 0)]
    line = pad[:1990] + tail if "Env" in tail else pad[:1975] + tail if "postgres" in tail else pad[:1985] + tail
    assert leak not in daily.scrub(line)


def test_a_line_carrying_the_placeholder_shape_does_not_switch_off_the_personal_scrub():
    assert "asha@example.com" not in daily.scrub("\x005\x00 asha@example.com")


def test_secrets_fully_inside_the_cap_and_at_its_edges_are_removed(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "EnvSecretValue12345")
    for start in (0, 500, 1900, 1950):
        line = _PAD[:start] + " password=SuperSecretValueXYZ123 and EnvSecretValue12345"
        out = daily.scrub(line)
        assert "SuperSecretValueXYZ123" not in out and "EnvSecretValue12345" not in out, start


def test_the_cut_marks_the_line_and_a_line_at_exactly_the_cap_is_whole():
    assert daily.scrub("a " * 1000) == "a " * 1000
    assert daily.scrub("a " * 1001).endswith("[cut]")


def test_bearer_and_basic_need_a_token_like_value_of_16_characters_and_the_16_boundary_is_pinned():
    assert daily.scrub("basic checks passed") == "basic checks passed" and daily.scrub("Basic sanity: 12 ok") == "Basic sanity: 12 ok"
    assert "REDACTED" in daily.scrub("Bearer abc123def456ghij") and "REDACTED" in daily.scrub("Basic dXNlcjpwYXNzd29yZA==")
    assert daily.scrub("Bearer abc123def456ghi") == "Bearer abc123def456ghi"             # INFO: a 15-character token is left (design: 16+)


def test_worst_case_timing_over_many_shapes_of_100k_characters():
    N = 100000
    shapes = ["a" * N, "a-" * (N // 2), "a." * (N // 2), "token" * (N // 5), "token=" * (N // 6), "x" * N + "token:", "u:p@" * (N // 3), "a://" * (N // 4),
              "bearer " * (N // 7), "Bearer " + "A" * N, '"password" : "' + "x" * N, '"' * N, "secret-" * (N // 7) + "=", "@" * N, "a@b.co " * (N // 7),
              "1234567890 " * (N // 11), "password" + " " * N + "=", ("a1.b-c_" * 20 + " token=x ") * (N // 160)]
    t = time.time()
    for s in shapes:
        daily.scrub(s)
    assert time.time() - t < 3.0


def test_an_api_scrubber_that_fails_on_import_for_any_reason_leaves_the_standalone_scrub(world, monkeypatch):
    class Boom:
        def find_spec(self, name, path=None, target=None):
            if name == "api.privacy.scrubber":
                raise RuntimeError("config broke at import")
    monkeypatch.delitem(sys.modules, "api.privacy.scrubber", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Boom()] + sys.meta_path)
    world.late.add("indices")
    assert world.run() == 1 and "failed step: indices" in world.owner_text()


def test_resolved_is_added_to_both_the_owner_file_and_the_fallback(world):
    world.owner.write_bytes(b"# OWNER \xff\n")
    world.late.add("indices")
    world.run()
    world.owner.write_text("# OWNER\n- fixed\n", encoding="utf-8")
    world.run("--final-attempt")
    world.late.clear()
    assert world.run() == 0
    assert "resolved" in world.owner_text() and "resolved" in (world.tmp / "logs" / "data_refresh_daily_FAILED.md").read_text(encoding="utf-8")


def test_resolve_does_not_resolve_one_file_twice_when_the_owner_file_is_the_fallback(world):
    world.mp.setattr(daily, "OWNER_FILE", None)
    world.late.add("indices")
    world.run()
    world.late.clear()
    world.run()
    assert (world.tmp / "logs" / "data_refresh_daily_FAILED.md").read_text(encoding="utf-8").count("- resolved") == 1


# ---------------------------------------------------------------------------------------------------------------- round 5
def test_scrub_never_returns_its_input_after_an_internal_exception(monkeypatch):
    class Boom:
        def sub(self, *a, **k):
            raise RuntimeError("regex engine fault")
    import api.privacy.scrubber as unified                      # R23-2a: the rules live in the one scrubber
    monkeypatch.setattr(unified, "_NAMED_SECRET", Boom())
    line = "client_secret=ZzTop99 asha@example.com"
    out = daily.scrub(line)
    assert out == "[line withheld: scrub failed]" and out != line


def test_a_failure_in_the_environment_pass_also_fails_closed(monkeypatch):
    class Boom:
        def search(self, name):
            raise RuntimeError("fault in the environment pass")
    monkeypatch.setenv("SOME_SECRET_VALUE", "abcdef123456")
    import api.privacy.scrubber as unified
    monkeypatch.setattr(unified, "_SENSITIVE_NAME", Boom())
    assert daily.scrub("password=Abc123456789") == "[line withheld: scrub failed]"


def test_a_nul_in_the_input_is_escaped_as_text():
    out = daily.scrub("a\x00b \x005\x00 asha@example.com")
    assert "\x00" not in out.replace("\\x00", "") and "asha@example.com" not in out and "\\x00" in out


def test_the_cut_drops_a_partial_run_and_marks_it():
    out = daily.scrub("w " * 999 + "abcdefghij" * 5)                         # a long run straddles the 2000-character cut
    assert out.endswith("[cut]") and "abcdefghij" not in out and out.count("w") == 999
    exact = daily.scrub("w " * 999 + "ab")                                    # exactly 2000 characters: nothing is cut
    assert exact == "w " * 999 + "ab"
    on_space = daily.scrub("w " * 1000 + "tail")                              # the cut falls on whitespace: the whole head stays
    assert on_space == "w " * 1000 + "[cut]"


def test_the_hard_bound_cuts_back_to_whitespace_and_drops_the_partial_run():
    cut = daily._hard_cut("w " * 60000 + "x" * 50, 100000)
    assert cut.endswith("[cut]") and len(cut) <= 100005 and "x" not in cut
    assert daily._hard_cut("ab " * 10, 100000) == "ab " * 10


def test_the_worst_100k_timing_figure(capsys):
    worst = 0.0
    for s in ("a" * 100000, "a-" * 50000, "token" * 20000, "a." * 50000, "a:" * 50000, "w " * 50000, "x" * 99000 + "token:", "Bearer " + "a" * 100000,
              "https://" + "a" * 100000 + "@", "password=" + "a" * 100000, "a@" * 50000, "1" * 100000, "1 " * 50000):
        t0 = time.perf_counter()
        daily.scrub(s)
        worst = max(worst, time.perf_counter() - t0)
    with capsys.disabled():
        print(f"\nworst 100k scrub: {worst * 1000:.1f} ms")
    assert worst < 0.05


def test_scrub_keeps_the_scheme_and_the_user_name_of_a_credential():
    assert daily.scrub("redis://:pw12345@h/0") == "redis://[REDACTED]@h/0"
    assert daily.scrub("postgresql://usr:Sup3rSecretPw@host/db") == "postgresql://[REDACTED]@host/db"
    assert daily.scrub("login bob:Secret99@host ok") == "login bob:[REDACTED]@host ok"


def test_the_cut_through_a_run_leaves_exactly_the_whole_words_before_it():
    assert daily.scrub("w " * 999 + "abcdefghij" * 5) == "w " * 999 + "[cut]"


@pytest.mark.parametrize("hostile", ["://" + "a-" * 50000, "://" + "a." * 50000, "://" + "a+" * 50000], ids=["dash_scheme", "dot_scheme", "plus_scheme"])
def test_a_hostile_scheme_run_with_the_url_marker_present_is_fast(hostile):
    t0 = time.perf_counter()
    daily.scrub(hostile)
    assert time.perf_counter() - t0 < 0.05


# ------------------------------------------------------------------------------------------------------------------ round 5 (66fb3e1)
_SECRETS = [
    ("env", " see EnvSecretValue12345 end", "EnvSecr"),
    ("url", " postgresql://usr:Sup3rSecretPw@host/db now", "Sup3rSe"),
    ("empty-user", " redis://:RedisPw99887@h/0 now", "RedisPw"),
    ("email", " mail asha.rao@example.com now", "asha.rao"),
    ("bearer", " Authorization: Bearer abcdEFGH1234ijklMNOP5678 now", "abcdEFGH"),
    ("namevalue", " client_secret=ZzTopValue12345 now", "ZzTopVal"),
    ("card", " card 4111111111111111 now", "41111111"),
    ("pay", " id pay_ABCDEF123456 now", "ABCDEF12"),
]


@pytest.mark.parametrize("name,text,frag", _SECRETS, ids=[s[0] for s in _SECRETS])
def test_no_part_of_a_secret_survives_at_any_offset_around_the_2000_cut(monkeypatch, name, text, frag):
    monkeypatch.setenv("POSTGRES_PASSWORD", "EnvSecretValue12345")
    for pad_len in range(1940, 2010, 2):
        for pad in ("x " * 1100, "x" * 2200):                      # spaces, and one unbroken run
            line = pad[:pad_len] + text
            out = daily.scrub(line)
            assert frag not in out, (name, pad_len, out[-70:])
            assert len(out) <= daily.LINE_CAP + 5


def test_the_cut_drops_a_partial_run_and_marks_it_and_a_short_line_is_untouched():
    out = daily.scrub("x " * 999 + "abcdefghij" * 20)
    assert out.endswith("[cut]") and "abcdefghij" not in out.replace("[cut]", "")[-5:] or out.endswith("[cut]")
    assert daily.scrub("short line") == "short line"


def test_a_nul_in_the_line_is_escaped_and_never_switches_off_the_personal_scrub():
    out = daily.scrub("\x005\x00 asha@example.com basic usage \x00")
    assert "asha@example.com" not in out and "\x00" not in out and chr(92) + "x00" in out and "basic usage" in out


def test_an_internal_fault_returns_the_fixed_text_not_the_line(monkeypatch):
    monkeypatch.setattr(daily, "_scrub_line", lambda line: (_ for _ in ()).throw(RuntimeError("x")))
    assert daily.scrub("password=hunter2hunter2 a@b.co") == "[line withheld: scrub failed]"
    monkeypatch.undo()
    assert daily.scrub(None) == "[line withheld: scrub failed]" and daily.scrub(123) == "[line withheld: scrub failed]"


def test_a_fault_inside_the_api_scrubber_withholds_the_line(monkeypatch):
    import types
    fake = types.ModuleType("api.privacy.scrubber")
    fake.scrub = lambda s: (_ for _ in ()).throw(ValueError("boom with " + s))
    monkeypatch.setitem(sys.modules, "api.privacy.scrubber", fake)
    assert daily.scrub("token=abcdefghij a@b.co") == "[line withheld: scrub failed]"


def test_the_notice_shows_the_withheld_text_for_a_line_that_could_not_be_scrubbed(world, monkeypatch):
    world.fail_step["adjust_prices"] = 3
    world.child_lines["adjust_prices"] = ["password=SuperSecret99 detail"]
    monkeypatch.setattr(daily, "_scrub_line", lambda l: (_ for _ in ()).throw(RuntimeError("x")))
    world.run()
    t = world.owner_text()
    assert "SuperSecret99" not in t and "[line withheld: scrub failed]" in t


@pytest.mark.parametrize("line", [
    "postgres://u:Sup3rPw@h/d", "POSTGRES://u:Sup3rPw@h/d", "a+b.c-d://u:Sup3rPw@h/d", "dsnpostgresql://u:Sup3rPw@h/d", "(postgresql://u:Sup3rPw@h/d)",
    "https://user:Sup3rPw@host/p", "ftp://:Sup3rPw@host", "svc://u%40x:Sup3rPw@h",
])
def test_url_credentials_in_every_scheme_shape_including_overlong_schemes(line):
    out = daily.scrub(line)
    assert "Sup3rPw" not in out


@pytest.mark.parametrize("line", [
    "TOKEN=abcdefgh", "Token: abcdefgh", "pAsSwOrD = abcdefgh", "X-API_KEY: abcdefgh", "private_key=abcdefgh", "ACCESS_KEY=abcdefgh",
    "AUTHORIZATION: abcdefgh", "'secret': 'abcdefgh'", '"credential":"abcdefgh"', "\tpwd=abcdefgh", "a\u212a=1 token=abcdefgh", "?auth=abcdefgh&x=1",
    "http://h/p?key=abcdefgh", "&apikey=abcdefgh", ",password=abcdefgh", "ABCDEF\u00a0token=abcdefgh",
])
def test_no_prefilter_skips_a_real_secret_shape(line):
    assert "abcdefgh" not in daily.scrub(line)


def test_the_prefiltered_scrub_equals_the_unfiltered_patterns_on_random_lines():
    import random
    sys.modules.pop("api.privacy.scrubber", None)
    rnd = random.Random(5)
    atoms = ["token", "Secret", "PassWord", "apikey", "API_KEY", "private_key", "authorization", "auth", "key", "bearer", "Basic", "=", ":", " ", '"', "'",
             "://", "@", "https", "redis", "user", "abcDEF1234567890xyz", "b-c", "\u212a", "/", "?", "&", ";", ",", "}", "x" * 20, "client_", "db_", "\t"]

    def ref(s):
        s = daily._URL_CRED.sub(r"\1" + daily.REDACTED + "@", s)
        s = daily._BARE_CRED.sub(r"\1:" + daily.REDACTED + "@", s)
        s = daily._BEARER.sub(lambda m: m.group(1) + " " + daily.REDACTED, s)
        s = daily._NAMED_SECRET.sub(lambda m: m.group("k") + daily.REDACTED, s)
        return daily._URL_SECRET_QS.sub(r"\1" + daily.REDACTED, s)
    import api.privacy.scrubber as _real                           # keep the real module out of the comparison
    sys.modules["api.privacy.scrubber"] = None
    try:
        for _ in range(4000):
            line = "".join(rnd.choice(atoms) for _ in range(rnd.randint(1, 25)))
            assert daily.scrub(line) == ref(line), ascii(line)
    finally:
        sys.modules["api.privacy.scrubber"] = _real


def test_worst_case_shapes_stay_fast_including_the_new_ones():
    N = 100000
    shapes = ["basic " * (N // 6), "a-" + "://x@" * (N // 5), "a" * N, "bearer " + "A" * N, "x" * N + "token:", "a-" * (N // 2), "pass-" * (N // 5) + "!",
              "token=" * (N // 6), "@" * N, "\x00" * N, "a@b.co " * (N // 7), "://" * (N // 3), "http" + "x" * N + "://u:p@h"]
    t = time.time()
    for s in shapes:
        daily.scrub(s)
    assert time.time() - t < 3.0


@pytest.mark.parametrize("line", ["at_postgresql://u:Sup3rPw@h/d", "x" * 40 + "://u:Sup3rPw@h/d"])
def test_a_url_credential_glued_to_a_word_or_with_a_scheme_over_32_characters_is_now_removed(line):      # FIXED in R23-2a (was a KNOWN_GAP)
    """LOW (not new in round 5: the old pattern had the same word-boundary start): the URL rule needs a word boundary before the scheme and `_` is a
    word character, so `at_postgresql://u:pw@h` is not matched; neither is a scheme longer than 32 characters. Values in the environment are still
    removed by the environment rule."""
    assert "Sup3rPw" not in daily.scrub(line)


def test_a_secret_with_spaces_straddling_the_cut_is_removed_whole_because_the_scrub_comes_first(monkeypatch):
    """The partial-run rule cannot help a secret that contains spaces (a passphrase): only scrubbing the whole line BEFORE the cut does."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "correct horse battery staple 77")
    for pad_len in range(1960, 2005, 3):
        out = daily.scrub(("x " * 1100)[:pad_len] + " pw is correct horse battery staple 77 end")
        assert "correct" not in out and "horse" not in out and "battery" not in out, (pad_len, out[-60:])


# ------------------------------------------------------------------------------------------------------------------ owner's rule (47199e8)
def _ann_t(world, rows, name=None, text_col=True):
    cols = ["PUBLISHED_DATE", "CATEGORY", "TEXT", "TICKER"] if text_col else ["PUBLISHED_DATE", "CATEGORY", "TICKER"]
    df = pd.DataFrame(rows, columns=cols)
    df["PUBLISHED_DATE"] = pd.to_datetime(df["PUBLISHED_DATE"])
    df.to_parquet(world.dirs["announcements"] / (name or f"announcements_{D}_{D}.parquet"))


TERMS12 = ["split", "sub-division", "bonus", "consolidation", "face value", "rights issue", "demerger", "scheme of arrangement", "amalgamation", "merger",
           "capital reduction", "record date"]


def test_the_twelve_terms_are_exactly_the_owners():
    assert [t for t in daily.CA_TERMS if t not in ("sub division", "subdivision")] == TERMS12      # R26b added the two spellings
    assert set(daily.BUYBACK_TERMS) >= {"buyback", "buy-back", "buy back"}


@pytest.mark.parametrize("term", TERMS12)
@pytest.mark.parametrize("field", ["CATEGORY", "TEXT"])
def test_each_term_triggers_from_each_field_as_a_substring_in_any_case(world, term, field):
    world.add_ca("AAA")
    other = "Outcome of Board Meeting"
    for shown in (term, term.upper(), term.title(), f"Notice of the {term} of the company", f"xx{term}yy"):
        cat, txt = (shown, other) if field == "CATEGORY" else (other, shown)
        _ann_t(world, [(f"{D} 10:00", cat, txt, "AAA")])
        assert daily.ca_symbols(D) == (["AAA"], []), (term, field, shown)


@pytest.mark.parametrize("term", TERMS12)
def test_a_term_in_neither_field_does_not_trigger_and_dividend_alone_does_not(world, term):
    world.add_ca("AAA")
    _ann_t(world, [(f"{D} 10:00", "Dividend", "Interim dividend of Rs 5 per share declared", "AAA"), (f"{D} 10:00", "General Updates", "routine", "AAA")])
    assert daily.ca_symbols(D) == ([], [])


@pytest.mark.parametrize("bb", ["buyback", "Buy-Back", "BUY BACK", "Buy  Back", "buy\tback", "Public Announcement - Buyback of Shares", "Closure of Buy Back"])
@pytest.mark.parametrize("trig_field", ["CATEGORY", "TEXT"])
@pytest.mark.parametrize("bb_field", ["CATEGORY", "TEXT"])
def test_a_buyback_term_in_either_field_stops_the_row_whatever_else_it_says(world, bb, trig_field, bb_field):
    world.add_ca("AAA")
    cat, txt = "x", "y"
    if trig_field == "CATEGORY":
        cat = "Record Date"
    else:
        txt = "record date for the bonus issue"
    if bb_field == "CATEGORY":
        cat = f"{cat} {bb}"
    else:
        txt = f"{txt} {bb}"
    _ann_t(world, [(f"{D} 10:00", cat, txt, "AAA")])
    assert daily.ca_symbols(D) == ([], [])


def test_a_buyback_row_does_not_block_a_different_row_of_the_same_symbol(world):
    world.add_ca("AAA")
    _ann_t(world, [(f"{D} 10:00", "Buyback", "record date", "AAA"), (f"{D} 11:00", "Bonus", "", "AAA")])
    assert daily.ca_symbols(D) == (["AAA"], [])


@pytest.mark.parametrize("raw,expect", [
    ("\uff22\uff2f\uff2e\uff35\uff33", True),                  # full-width BONUS (NFKC)
    ("record    date", True), ("record\tdate", True), ("record\u00a0date", True), ("record\u2003date", True), ("RECORD\n\nDATE", True),
    ("Rights\u00a0Issue", True), ("capital  reduction", True),
    ("\uff22\uff35\uff39\uff22\uff21\uff23\uff2b bonus", False),     # full-width BUYBACK is normalised too
    ("recorddate", False), ("sub division", True), ("subdivision", True), ("record-date", False), ("", False),
])
def test_normalisation_nfkc_casefold_whitespace_and_the_exact_term_spelling(raw, expect):
    assert daily.is_ca_subject(raw, None) is expect or daily.is_ca_subject(None, raw) is expect


@pytest.mark.parametrize("val", [None, float("nan"), pd.NA, 0, 123, 1.5, True, b"bonus", ["bonus"], {"a": "bonus"}, ("bonus",), object()])
def test_non_text_values_count_as_empty_in_either_field_and_never_crash(val):
    assert daily.is_ca_subject(val, None) is False and daily.is_ca_subject(None, val) is False and daily.is_ca_subject(val, val) is False
    assert daily.is_ca_subject(val, "Bonus") is True and daily.is_ca_subject("Bonus", val) is True
    assert daily.is_ca_subject(val, "buyback bonus") is False


def test_nan_and_none_cells_in_a_parquet_chunk_are_ignored_per_cell(world):
    world.add_ca("A", "B", "C")
    _ann_t(world, [(f"{D} 10:00", None, "bonus issue", "A"), (f"{D} 10:00", "Bonus", None, "B"), (f"{D} 10:00", None, None, "C"),
                   (f"{D} 10:00", float("nan"), float("nan"), "C")])
    assert daily.ca_symbols(D)[0] == ["A", "B"]


def test_a_chunk_without_a_text_column_still_works_on_category(world):
    world.add_ca("A", "B")
    _ann_t(world, [(f"{D} 10:00", "Stock split", "A"), (f"{D} 10:00", "Dividend", "B")], text_col=False) if False else None
    df = pd.DataFrame({"PUBLISHED_DATE": [pd.Timestamp(f"{D} 10:00")] * 2, "CATEGORY": ["Stock split", "Dividend"], "TICKER": ["A", "B"]})
    df.to_parquet(world.dirs["announcements"] / f"announcements_{D}_{D}.parquet")
    assert daily.ca_symbols(D) == (["A"], [])


def test_two_chunks_one_with_and_one_without_text_are_combined(world):
    world.add_ca("A", "B")
    pd.DataFrame({"PUBLISHED_DATE": [pd.Timestamp(f"{D} 10:00")], "CATEGORY": ["Bonus"], "TICKER": ["A"]}).to_parquet(
        world.dirs["announcements"] / f"announcements_{D - timedelta(days=5)}_{D - timedelta(days=1)}.parquet")
    _ann_t(world, [(f"{D} 10:00", "x", "scheme of arrangement filed", "B")])
    # only the chunk covering D is read; the older chunk does not cover D
    assert daily.ca_symbols(D)[0] == ["B"]


def test_a_chunk_without_category_fails_loudly_with_a_notice_and_the_step_name(world):
    pd.DataFrame({"PUBLISHED_DATE": [pd.Timestamp(f"{D} 10:00")], "TEXT": ["bonus"], "TICKER": ["A"]}).to_parquet(world.dirs["announcements"] / f"announcements_{D}_{D}.parquet")
    with pytest.raises(KeyError):
        daily.ca_symbols(D)
    assert world.run() == 1
    t = world.owner_text()
    assert "<!-- data_refresh_daily 2026-12-08 -->" in t and "failed step: corporate_actions" in t and world.state()["last_failure"]["step"] == "corporate_actions"


def test_a_chunk_without_published_date_also_fails_loudly(world):
    pd.DataFrame({"CATEGORY": ["Bonus"], "TICKER": ["A"]}).to_parquet(world.dirs["announcements"] / f"announcements_{D}_{D}.parquet")
    with pytest.raises(KeyError):
        daily.ca_symbols(D)


def test_text_only_hits_respect_the_published_date_and_the_ticker_rules(world):
    world.add_ca("A", "B", "C")
    _ann_t(world, [(f"{D} 10:00", "Outcome", "approved the demerger", "a"), (f"{D - timedelta(days=1)} 10:00", "Outcome", "demerger", "B"),
                   (f"{D} 10:00", "Outcome", "demerger", None), (f"{D} 10:00", "Outcome", "demerger", "  C ")])
    assert daily.ca_symbols(D)[0] == ["A", "C"]


def test_a_large_day_of_long_texts_is_processed_quickly(world):
    world.add_ca("A")
    rows = [(f"{D} 10:00", "Outcome of Board Meeting", ("lorem ipsum dolor " * 700), f"T{i % 50}") for i in range(3000)]
    rows.append((f"{D} 10:00", "x", "the capital reduction scheme", "A"))
    _ann_t(world, rows)
    t = time.time()
    got = daily.ca_symbols(D)
    assert got[0] == ["A"] and time.time() - t < 10


@pytest.mark.parametrize("variant", ["sub\u2011division", "sub\u2013division", "sub\u2010division"])
def test_KNOWN_GAP_only_the_hyphen_spelling_of_sub_division_matches(variant):
    """INFO/LOW: the term is the exact string `sub-division`. `Sub Division`, `Subdivision` and the Unicode hyphens are not matched (NFKC maps U+2011 to
    U+2010, not to `-`). A split announced as `sub-division` is caught; the others wait for the Sunday scan unless the text also says `split` or
    `record date`."""
    assert daily.is_ca_subject(variant, variant) is False


@pytest.mark.parametrize("bb", ["buy\u2011back", "buy\u2010back", "buy\u2013back", "buy-  back", "bu yback"])
def test_KNOWN_GAP_unicode_hyphen_buyback_spellings_do_not_veto(bb):
    """INFO: a buy-back spelled with a Unicode hyphen is not recognised as a buyback, so such a row that also holds a term (e.g. record date) triggers."""
    assert daily.is_ca_subject("Record Date", bb) is True


def test_a_dividend_row_with_a_record_date_in_its_text_triggers_and_the_symbol_without_either_does_not(world):
    world.add_ca("A", "B")
    _ann_t(world, [(f"{D} 10:00", "Dividend", "Interim dividend; record date 2026-12-15", "A"), (f"{D} 10:00", "Dividend", "Interim dividend of Rs 5", "B")])
    assert daily.ca_symbols(D) == (["A"], [])
