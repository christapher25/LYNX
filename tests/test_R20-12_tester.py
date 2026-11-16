"""TESTER edge cases for the R20-12 symbol-level retry in data/ingest_corporate_actions.py refresh mode. No network."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from data import ingest_corporate_actions as ing
from tests.test_ingest_corporate_actions import (NEW_2026, OLD_2026, Fake, _flaky, env, manifest_records,  # noqa: F401
                                                 seed)

FROM = date(2026, 9, 1)


class Numbered(Fake):
    """Every call for a symbol in `fail` raises an error that names its attempt number."""

    def __init__(self, records, fail):
        super().__init__(records)
        self.fail, self.n = set(fail), {}

    def __call__(self, session, symbol, year):
        self.calls.append((symbol, year))
        if symbol in self.fail:
            self.n[symbol] = self.n.get(symbol, 0) + 1
            raise ConnectionError(f"timeout attempt {self.n[symbol]}")
        return self.records.get((symbol, year), [])


def test_write_failure_then_retry_success_gains_the_row_once(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    env.fake.records = {("AAA", 2026): NEW_2026}
    real, calls = ing.write_parquet_atomic, []

    def flaky_write(df, path):
        calls.append(Path(path).stem)
        if len(calls) == 1:
            raise OSError("file locked by scanner")
        return real(df, path)

    monkeypatch.setattr(ing, "write_parquet_atomic", flaky_write)
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    df = pd.read_parquet(env.out / "AAA.parquet")
    assert len(df) == 2 and (df["raw_subject"] == "Interim Dividend - Rs 5 Per Share").sum() == 1
    assert calls == ["AAA", "AAA"] and env.waits == [60]
    assert [r["status"] for r in manifest_records(env)] == ["ok"]
    assert not [p for p in env.out.iterdir() if p.suffix != ".parquet"]          # no temp file left behind


def test_failed_record_carries_the_last_attempts_error(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    monkeypatch.setattr(ing, "fetch_symbol_year", Numbered({}, {"AAA"}))
    summary = ing.run_refresh(FROM)
    assert summary["failed"] == ["AAA"]
    (r,) = manifest_records(env)
    assert r["status"] == "failed" and "attempt 3" in r["error"]


def test_retry_rounds_zero_fails_at_once_without_waiting(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    before = (env.out / "AAA.parquet").read_bytes()
    fake = _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026}, {("AAA", 2026): 1})
    monkeypatch.setattr(ing, "RETRY_ROUNDS", 0)
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 1
    assert fake.calls == [("AAA", 2026)] and env.waits == []
    assert [r["status"] for r in manifest_records(env)] == ["failed"]
    assert (env.out / "AAA.parquet").read_bytes() == before


def test_wait_uses_the_module_constant_at_call_time(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026}, {("AAA", 2026): 2})
    monkeypatch.setattr(ing, "RETRY_WAIT_SECONDS", 7)
    ing.run_refresh(FROM)
    assert env.waits == [7, 7]


def test_interrupt_during_the_wait_then_resume(env, monkeypatch):
    """The process dies in the retry wait: first-pass successes are already in the manifest, the failed symbol's file is
    untouched and has no record (the trade-off in the dev report); a rerun then refreshes it normally."""
    seed(env, "AAA", {2026: OLD_2026})
    seed(env, "BBB", {2026: OLD_2026})
    a_before = (env.out / "AAA.parquet").read_bytes()
    _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026, ("BBB", 2026): NEW_2026}, {("AAA", 2026): 1})

    def killed(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(ing, "_retry_wait", killed)
    with pytest.raises(KeyboardInterrupt):
        ing.run_refresh(FROM)
    assert {r["trade_date"]: r["status"] for r in manifest_records(env)} == {"BBB": "ok"}
    assert (env.out / "AAA.parquet").read_bytes() == a_before
    assert len(pd.read_parquet(env.out / "BBB.parquet")) == 2

    monkeypatch.setattr(ing, "_retry_wait", env.waits.append)
    summary = ing.run_refresh(FROM)
    assert summary["failed"] == [] and summary["first_pass_failed"] == [] and list(summary["gained"]) == ["AAA"]
    assert len(pd.read_parquet(env.out / "BBB.parquet")) == 2                  # BBB not doubled by the rerun


@pytest.mark.xfail(strict=True, reason="finding 2: a symbol whose file vanished before its retry is counted as recovered")
def test_file_removed_before_retry_is_not_counted_recovered(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026}, {("AAA", 2026): 1})

    def remove_then_wait(seconds):
        (env.out / "AAA.parquet").unlink()

    monkeypatch.setattr(ing, "_retry_wait", remove_then_wait)
    summary = ing.run_refresh(FROM)
    assert summary["recovered"] == []
