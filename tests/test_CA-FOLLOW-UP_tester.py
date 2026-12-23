"""CA-FOLLOW-UP, TESTER: the refusal outlives the refresh window when nothing stored changed; acknowledgements; failures. Synthetic files only."""
from datetime import date

import pandas as pd
import pytest

from data import ingest_corporate_actions as ing
from tests.test_ingest_corporate_actions import env, rec, seed                  # noqa: F401

FROM, PAST = date(2026, 9, 1), date(2026, 10, 16)
DAY, KEY_DAY = "15-Oct-2026", "2026-10-15"
BONUS = "Bonus 1:1"
SPLIT_HALF = "Face Value Split From Rs 10/- To Rs 5/-"                          # factor 0.5, the same number as a 1:1 bonus
BOTH_HALF = "Bonus 1:1 / Face Value Split From Rs 10/- To Rs 5/-"               # parsed as the bonus only


def first_run(env, stored, fetched):
    seed(env, "AAA", {2026: [rec(s, DAY) for s in stored]})
    env.fake.records = {("AAA", 2026): [rec(s, DAY) for s in (*stored, *fetched)]}
    return ing.run_refresh(FROM)


def legacy_row(env):
    """A combined notice as the old parser stored it: the bonus factor only (0.5), the split missing."""
    seed(env, "AAA", {2026: [rec(BOTH_HALF, DAY)]})
    table = pd.read_parquet(env.out / "AAA.parquet")
    table["adjustment_factor"] = 0.5
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    env.fake.records = {("AAA", 2026): [rec(BOTH_HALF, DAY), rec(SPLIT_HALF, DAY)]}
    assert len(ing.run_refresh(FROM)["refused"]) == 1


@pytest.mark.xfail(strict=True, reason="MEDIUM: the unchanged stored factor equals the refused one, so the entry is cleared although nothing changed")
def test_a_refused_half_of_a_legacy_row_is_still_stated_after_the_window_moves(env):
    legacy_row(env)
    assert len(ing.run_refresh(PAST)["refused"]) == 1


def test_that_refusal_is_stated_while_the_window_still_covers_it(env):
    legacy_row(env)
    assert len(ing.run_refresh(FROM)["refused"]) == 1


@pytest.mark.xfail(strict=True, reason="LOW: a list that cannot be written fails the refresh after its files were written")
def test_a_list_that_cannot_be_written_does_not_fail_the_refresh(env, monkeypatch):
    def boom(entries):
        raise PermissionError("locked")
    monkeypatch.setattr(ing, "_save_refusals", boom)
    assert len(first_run(env, [BONUS], ["Bonus 2:1"])["refused"]) == 1


def test_a_refused_notice_with_another_factor_survives_the_moved_window(env):
    first_run(env, [BONUS], ["Bonus 2:1"])
    assert len(ing.run_refresh(PAST)["refused"]) == 1


def test_the_same_refusal_twice_is_one_entry_and_the_stored_file_is_untouched(env):
    first_run(env, [BONUS], ["Bonus 2:1"])
    before = (env.out / "AAA.parquet").read_bytes()
    assert len(ing.run_refresh(FROM)["refused"]) == 1 and len(ing.outstanding_refusals()) == 1
    assert (env.out / "AAA.parquet").read_bytes() == before


def test_an_acknowledgement_does_not_cover_a_new_wording_with_another_factor(env):
    first_run(env, [BONUS], ["Bonus 2:1"])
    ing.acknowledge("AAA", KEY_DAY, "checked")
    env.fake.records[("AAA", 2026)] = [rec(BONUS, DAY), rec("Bonus 3:1", DAY)]
    (open_entry,) = ing.run_refresh(FROM)["refused"]
    assert open_entry["subject"] == "Bonus 3:1" and "acknowledged" not in open_entry


def test_an_interrupted_save_leaves_the_old_list(env, monkeypatch):
    import config
    from pathlib import Path
    first_run(env, [BONUS], ["Bonus 2:1"])
    old = config.CORP_ACTIONS_REFUSED_PATH.read_bytes()

    def boom(self, target):
        raise KeyboardInterrupt
    monkeypatch.setattr(Path, "replace", boom)
    with pytest.raises(KeyboardInterrupt):
        ing.acknowledge("AAA", KEY_DAY, "checked")
    assert config.CORP_ACTIONS_REFUSED_PATH.read_bytes() == old


def test_a_window_past_the_date_clears_nothing_even_when_the_year_answers_without_the_notice(env):
    first_run(env, [BONUS], ["Bonus 2:1"])
    env.fake.records[("AAA", 2026)] = [rec(BONUS, DAY)]
    assert len(ing.run_refresh(PAST)["refused"]) == 1


def test_an_acknowledgement_does_not_carry_over_to_the_same_wording_read_as_another_factor(env):
    import json
    import config
    first_run(env, [BONUS], ["Bonus 2:1"])
    ing.acknowledge("AAA", KEY_DAY, "checked")
    entries = ing.outstanding_refusals()
    entries[0]["factor"] = 0.25                                                   # as if the parser read it differently then
    config.CORP_ACTIONS_REFUSED_PATH.write_text(json.dumps(entries), encoding="utf-8")
    (open_entry,) = ing.run_refresh(FROM)["refused"]
    assert "acknowledged" not in open_entry
