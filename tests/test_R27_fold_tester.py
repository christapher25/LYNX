"""R27-FOLD TESTER: the code record, repeatability on a device, unlabelled candidates, the promoter builder's sidecar. Synthetic only."""
import dataclasses
import json
import os

import numpy as np
import pandas as pd
import pytest

from prism import fold as F, head_train
from tests.test_R27_fold import Encoder, _inputs, _spec, _val

DEVICE = os.environ.get("TESTER_DEVICE", "cpu")


def test_two_runs_on_the_device_give_the_same_validation_scores(tmp_path):
    enc = Encoder().to(DEVICE)
    a = F.train_val(_inputs(tmp_path / "a"), _spec(tmp_path), enc, tmp_path / "o1", DEVICE)
    b = F.train_val(_inputs(tmp_path / "b"), _spec(tmp_path), enc, tmp_path / "o2", DEVICE)
    pd.testing.assert_frame_equal(_val(a), _val(b))
    assert np.isfinite(_val(a)["score"]).all()


def test_the_test_year_runs_on_the_device(tmp_path, monkeypatch):
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    inp, enc, spec = _inputs(tmp_path), Encoder().to(DEVICE), _spec(tmp_path)
    F.train_val(inp, spec, enc, tmp_path / "o", DEVICE)
    F.decide(lambda h, end: inp, tmp_path / "o", years=(2015,), horizons=(20,))
    assert len(pd.read_parquet(F.test_year(inp, spec, enc, tmp_path / "o", DEVICE)))


def test_candidates_without_a_label_stay_blank_and_are_still_scored(tmp_path):
    inp = _inputs(tmp_path)
    none = inp.rows["symbol"] == "S03"
    inp.rows.loc[none, "y_net"] = np.nan
    inp.rows["label_end_date"] = inp.rows["label_end_date"].astype(object)
    inp.rows.loc[none, "label_end_date"] = pd.NaT
    s = _val(F.train_val(inp, _spec(tmp_path), Encoder(), tmp_path / "o"))
    mine = s[s["symbol"] == "S03"]
    assert len(mine) and mine["y_net"].isna().all() and np.isfinite(mine["score"]).all()


def test_the_record_names_the_code_the_run_started_with(tmp_path, monkeypatch):
    now = {"kg/sector_map.csv": "before"}
    real = head_train.train_model

    def commit_during_the_fit(*a, **k):
        now["kg/sector_map.csv"] = "after"
        return real(*a, **k)

    monkeypatch.setattr(F.head_train, "train_model", commit_during_the_fit)
    folder = F.train_val(_inputs(tmp_path), _spec(tmp_path, tree=lambda: dict(now)), Encoder(), tmp_path / "o")
    assert json.loads((folder / "run_record.json").read_text())["code"]["files"]["kg/sector_map.csv"] == "before"
