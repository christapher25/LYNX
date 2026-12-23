"""CA-FOLLOW-UP round 2, TESTER: a stored row whose subject is merely reworded is not a change. Synthetic files only."""
import pandas as pd

from data import ingest_corporate_actions as ing
from tests.test_CA_follow_up import BONUS, FROM, refresh, rec, seed            # noqa: F401
from tests.test_ingest_corporate_actions import env                            # noqa: F401
from datetime import date

DAY = "15-Oct-2026"
BOTH_HALF, HALF = "Bonus 1:1 / Face Value Split From Rs 10/- To Rs 5/-", "Face Value Split From Rs 10/- To Rs 5/-"


def test_a_reworded_stored_subject_does_not_clear_the_refusal(env):
    seed(env, "AAA", {2026: [rec(BOTH_HALF, DAY)]})
    table = pd.read_parquet(env.out / "AAA.parquet")
    table["adjustment_factor"] = 0.5
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    env.fake.records = {("AAA", 2026): [rec(BOTH_HALF, DAY), rec(HALF, DAY)]}
    assert len(ing.run_refresh(FROM)["refused"]) == 1
    table["raw_subject"] = table["raw_subject"] + " (revised)"
    ing.write_parquet_atomic(table, env.out / "AAA.parquet")
    assert len(ing.run_refresh(date(2026, 10, 16))["refused"]) == 1
