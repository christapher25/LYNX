"""CA-FOLLOW-UP: a refresh never appends a second split or bonus factor for one day; what it refuses is reported until a later refresh clears it.
Synthetic files only."""
from datetime import date

import pandas as pd
import pytest

from data import ingest_corporate_actions as ing
from tests.test_ingest_corporate_actions import env, rec, seed                  # noqa: F401  the fixture: tmp dirs, stubbed fetch

FROM = date(2026, 9, 1)
DAY, KEY_DAY = "15-Oct-2026", "2026-10-15"
BONUS, SPLIT = "Bonus 1:1", "Face Value Split From Rs 10/- To Rs 2/-"
BOTH = "Bonus 1:1 / Face Value Split From Rs 10/- To Rs 2/-"


def refresh(env, stored, fetched, symbol="AAA"):
    seed(env, symbol, {2026: [rec(s, DAY) for s in stored] or [rec("Interim Dividend - Rs 6 Per Share", "29-Apr-2026")]})
    have = [rec(s, DAY) for s in stored] or [rec("Interim Dividend - Rs 6 Per Share", "29-Apr-2026")]
    env.fake.records = {(symbol, 2026): have + [rec(s, DAY) for s in fetched]}
    summary = ing.run_refresh(FROM)
    table = pd.read_parquet(env.out / f"{symbol}.parquet")
    return summary, list(table["raw_subject"])


@pytest.mark.parametrize("stored, fetched", [
    ([BONUS], ["Bonus 2:1"]),                                  # same type, another factor
    ([SPLIT], ["Face Value Split From Rs 10/- To Re 1/-"]),
    ([BOTH], [SPLIT]),                                         # combined stored, one half restated
    ([BOTH], [BONUS + " (revised)", "Bonus 3:1"]),
    ([SPLIT], [BOTH]),                                         # one half stored, the combined notice arrives
    ([BONUS], [BOTH]),
])
def test_a_second_factor_is_refused_and_reported(env, stored, fetched):
    summary, subjects = refresh(env, stored, fetched)
    assert subjects == stored
    assert {r["subject"] for r in summary["refused"]} == set(fetched)
    assert all(r["symbol"] == "AAA" and r["ex_date"] == KEY_DAY and r["stored"] for r in summary["refused"])


@pytest.mark.parametrize("stored, fetched", [
    ([BONUS], [SPLIT]),                                        # two plain separate actions on one day
    ([SPLIT], [BONUS]),
    ([], [BONUS, SPLIT]),
    ([BONUS], ["Interim Dividend - Rs 5 Per Share"]),
    (["Bonus"], ["Bonus 1:1"]),                                # the stored row carries no factor
])
def test_what_adds_no_second_factor_still_arrives(env, stored, fetched):
    summary, subjects = refresh(env, stored, fetched)
    assert set(subjects) >= set(stored) | set(fetched) and summary["refused"] == []


@pytest.mark.parametrize("fetched", [["Bonus 1:1", "Bonus 2:1"], [BOTH, SPLIT], [BOTH, BONUS]])
def test_two_new_factors_of_one_day_are_both_refused(env, fetched):
    summary, subjects = refresh(env, [], fetched)
    assert not set(subjects) & set(fetched) and len(summary["refused"]) == 2


def test_a_section_c_line_gets_no_factor_but_keeps_its_dividend(env, monkeypatch):
    monkeypatch.setattr(ing, "SECTION_C", {("AAA", KEY_DAY)})
    summary, subjects = refresh(env, [], [SPLIT, "Interim Dividend - Rs 5 Per Share"])
    assert SPLIT not in subjects and "Interim Dividend - Rs 5 Per Share" in subjects
    assert [r["reason"] for r in summary["refused"]] == ["the line is on CA-COMBINED section C"]


def test_the_section_c_list_is_the_sixteen_lines():
    assert len(ing.SECTION_C) == 16 and ("DELTACORP", "2008-01-15") in ing.SECTION_C and ("RADIOCITY", "2023-01-13") in ing.SECTION_C


def plain(env, records):
    env.fake.records[("AAA", 2026)] = records


def test_a_refusal_is_stated_every_day_until_a_covering_fetch_no_longer_has_it(env, capsys):
    refresh(env, [BONUS], ["Bonus 2:1"])
    seed(env, "BBB", {2026: [rec("Interim Dividend - Rs 6 Per Share", "29-Apr-2026")]})
    env.fake.records[("BBB", 2026)] = [rec("Interim Dividend - Rs 6 Per Share", "29-Apr-2026")]
    assert len(ing.run_refresh(FROM, symbols=["BBB"])["refused"]) == 1                 # another symbol's refresh clears nothing
    plain(env, [rec(BONUS, DAY)])
    assert len(ing.run_refresh(date(2026, 10, 16))["refused"]) == 1                    # the window has moved past the date
    plain(env, [])
    assert len(ing.run_refresh(FROM)["refused"]) == 1                                  # an empty answer
    plain(env, RuntimeError("down"))
    assert len(ing.run_refresh(FROM)["refused"]) == 1                                  # a failed fetch
    plain(env, [rec(BONUS, DAY), rec("Bonus 2:1", DAY)])
    capsys.readouterr()
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-2] == "REFUSED corporate actions: 1" and "AAA 2026-10-15" in out[-1] and "bonus 0.5" in out[-1] and "0.333333" in out[-1]
    plain(env, [rec(BONUS, DAY)])                                                      # the notice is gone
    assert ing.run_refresh(FROM)["refused"] == [] and ing.outstanding_refusals() == []


def test_stored_rows_that_now_give_the_factor_clear_it(env):
    refresh(env, [BONUS], ["Bonus 2:1"])
    table = pd.read_parquet(env.out / "AAA.parquet")
    table.loc[table["raw_subject"] == BONUS, "adjustment_factor"] = 1 / 3
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    plain(env, [])
    assert ing.run_refresh(FROM)["refused"] == []


def test_lead_acknowledges_with_a_reason_and_the_entry_is_kept(env, capsys):
    refresh(env, [BONUS], ["Bonus 2:1"])
    for bad in (["--acknowledge", "AAA", KEY_DAY], ["--acknowledge", "AAA", KEY_DAY, "--reason", "  "],
                ["--acknowledge", "AAA", "2026-10-16", "--reason", "x"]):
        with pytest.raises(SystemExit):
            ing.cli(bad)
    assert ing.cli(["--acknowledge", "AAA", KEY_DAY, "--reason", "a reworded copy"]) == 0
    assert ing.run_refresh(FROM)["refused"] == []                                      # the same notice again: still acknowledged
    (entry,) = ing.outstanding_refusals()
    assert entry["acknowledged"]["reason"] == "a reworded copy" and ing.refusal_lines([entry]) == ["REFUSED corporate actions: 0"]


@pytest.mark.parametrize("name", ["run_data_refresh", "run_data_refresh_daily"])
def test_both_runners_end_with_the_open_refusals_and_keep_their_exit_code(env, monkeypatch, name, tmp_path):
    import importlib

    from loguru import logger
    refresh(env, [BONUS], ["Bonus 2:1"])
    job = importlib.import_module(f"scripts.{name}")
    rdr = importlib.import_module("scripts.run_data_refresh")
    monkeypatch.setattr(rdr, "LOG_DIR", tmp_path / "logs")
    daily = importlib.import_module("scripts.run_data_refresh_daily")
    monkeypatch.setattr(daily.RefreshLock, "acquire", lambda self, *a: False)          # the shortest way through main()
    said = []
    sink = logger.add(said.append, format="{message}")
    assert job.main([]) == 0
    logger.remove(sink)
    assert "REFUSED corporate actions: 1" in said[-2] and "AAA 2026-10-15" in said[-1]


def test_no_refusal_states_zero(env, capsys):
    refresh(env, [], [])
    capsys.readouterr()
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0 and "REFUSED corporate actions: 0" in capsys.readouterr().out


@pytest.mark.parametrize("broken", ["{not json", '{"symbol": "AAA"}', "[1]"])
def test_an_unreadable_list_warns_is_left_alone_and_never_fails_the_refresh(env, capsys, broken):
    import config
    config.CORP_ACTIONS_REFUSED_PATH.write_text(broken, encoding="utf-8")
    seed(env, "AAA", {2026: [rec(BONUS, DAY)]})
    env.fake.records = {("AAA", 2026): [rec(BONUS, DAY), rec("Bonus 2:1", DAY)]}
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    assert config.CORP_ACTIONS_REFUSED_PATH.read_text(encoding="utf-8") == broken      # never overwritten: it may hold history
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-2] == "REFUSED corporate actions: 1" and "AAA 2026-10-15" in out[-1]   # this run's refusals are still stated


HALF = "Face Value Split From Rs 10/- To Rs 5/-"                                       # factor 0.5, the same number as a 1:1 bonus


def test_a_refusal_whose_factor_already_equalled_a_stored_one_is_not_cleared_by_that(env):
    """TESTER finding 1: a combined row the old parser stored as the bonus only; the split half is refused. Nothing changed on disk."""
    seed(env, "AAA", {2026: [rec("Bonus 1:1 / Face Value Split From Rs 10/- To Rs 5/-", DAY)]})
    table = pd.read_parquet(env.out / "AAA.parquet")
    table["adjustment_factor"] = 0.5
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    env.fake.records = {("AAA", 2026): [rec("Bonus 1:1 / Face Value Split From Rs 10/- To Rs 5/-", DAY), rec(HALF, DAY)]}
    assert len(ing.run_refresh(FROM)["refused"]) == 1
    for window in (FROM, date(2026, 10, 16), date(2026, 10, 16)):
        assert len(ing.run_refresh(window)["refused"]) == 1


def test_two_refused_new_notices_record_the_rows_that_are_stored(env):
    summary, _ = refresh(env, [BONUS], [HALF, "Face Value Split From Rs 10/- To Rs 2/-"])
    assert [[(t, f) for t, f, _ in r["stored"]] for r in summary["refused"]] == [[("bonus", 0.5)]] * 2
    assert len(ing.run_refresh(date(2026, 10, 16))["refused"]) == 2


def test_stored_rows_changed_to_give_the_factor_clear_it_although_the_notice_is_still_fetched(env):
    refresh(env, [BONUS], ["Bonus 2:1"])
    table = pd.read_parquet(env.out / "AAA.parquet")
    table.loc[table["raw_subject"] == BONUS, "adjustment_factor"] = 1 / 3
    table.loc[table["raw_subject"] == BONUS, "action_type"] = "split"                 # so the notice is not a reworded duplicate
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    plain(env, [rec("Bonus 2:1", DAY)])
    assert ing.run_refresh(FROM)["refused"] == [] and ing.outstanding_refusals() == []


def test_a_list_that_cannot_be_written_warns_and_does_not_fail_the_refresh(env, monkeypatch, capsys):
    def locked(entries):
        raise PermissionError("locked")
    monkeypatch.setattr(ing, "_save_refusals", locked)
    seed(env, "AAA", {2026: [rec(BONUS, DAY)]})
    env.fake.records = {("AAA", 2026): [rec(BONUS, DAY), rec("Bonus 2:1", DAY)]}
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    assert "REFUSED corporate actions: 1" in capsys.readouterr().out
