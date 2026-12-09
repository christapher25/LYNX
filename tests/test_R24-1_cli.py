"""R24-1: the forward log's drivers (mature, calibrate, CLI). Synthetic data and a fake provider only: nothing reads or writes real data, and
the real M4 provider is never constructed here."""
import importlib.util
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_for_cli", "test_R24-1_forward_log.py")
T, NEXT, SYMS = A.T, A.NEXT, A.SYMS


class OutcomeProvider(A.FakeProvider):
    """outcomes(week, h): the matured frame, or None while the data on disk cannot give it yet."""

    def __init__(self, ready=True, **kw):
        super().__init__(**kw)
        self.ready = ready
        self.calls = []

    def outcomes(self, week, horizon):
        self.calls.append((pd.Timestamp(week), horizon))
        if not self.ready:
            return None
        syms = [f"{s}{i}" for i, s in enumerate(SYMS * 5)]
        return pd.DataFrame({"decision_date": pd.Timestamp(week), "symbol": syms, "horizon": horizon, "y_net": 0.01, "fill_status": "FILLED",
                             "entry_date": pd.Timestamp(week) + pd.Timedelta(days=3),
                             "label_end_date": pd.Timestamp(week) + pd.Timedelta(days=30), "matured_at": pd.Timestamp("2027-03-01")})


# ---------------------------------------------------------------------------------------------------------------- mature
def _decided(w):
    A.run_decide(w)
    return w


def test_mature_writes_an_outcome_only_once_it_has_matured_and_never_twice(tmp_path):
    w = A.make_world(tmp_path)
    _decided(w)
    prov = OutcomeProvider()
    w["clock"].set("2027-02-20 12:00:00")
    assert fl.mature(w["log"], prov) == {"written": 0, "not_yet": 2, "already": 0}
    assert [b["kind"] for b in A.after_go_live(w["log"])] == ["decision"]
    w["clock"].set("2027-03-01 20:00:00")
    assert fl.mature(w["log"], prov) == {"written": 2, "not_yet": 0, "already": 0}
    assert fl.mature(w["log"], prov) == {"written": 0, "not_yet": 0, "already": 2}
    assert sorted(b["horizon"] for b in w["log"].blocks() if b["kind"] == "outcome") == [20, 60]
    assert w["log"].verify_chain() == []


def test_mature_skips_weeks_the_data_cannot_yet_give(tmp_path):
    w = A.make_world(tmp_path)
    _decided(w)
    w["clock"].set("2027-03-01 20:00:00")
    assert fl.mature(w["log"], OutcomeProvider(ready=False))["not_yet"] == 2
    assert [b["kind"] for b in A.after_go_live(w["log"])] == ["decision"]


def test_mature_never_asks_about_a_missed_week(tmp_path):
    log = A.mklog(tmp_path, A.Clock("2027-01-11 10:00:00"))
    log.record_missed(T, NEXT, "stale")
    log.clock.set("2027-03-01 20:00:00")
    prov = OutcomeProvider()
    assert fl.mature(log, prov) == {"written": 0, "not_yet": 0, "already": 0} and prov.calls == []


def test_a_data_difference_found_later_goes_to_corrections_not_the_outcome(tmp_path):
    w = A.make_world(tmp_path)
    _decided(w)
    w["clock"].set("2027-03-01 20:00:00")
    fl.mature(w["log"], OutcomeProvider())
    changed = OutcomeProvider()
    changed.outcomes = lambda wk, h: OutcomeProvider().outcomes(wk, h).assign(y_net=0.5)
    w["clock"].set("2027-04-01 12:00:00")
    assert fl.recheck(w["log"], changed) == {"corrections": 2, "same": 0}
    kinds = [b["kind"] for b in A.after_go_live(w["log"])]
    assert kinds.count("outcome") == 2 and kinds.count("correction") == 2
    assert float(w["log"].read_outcome(T, 20)["y_net"].iloc[0]) == 0.01
    assert fl.recheck(w["log"], changed) == {"corrections": 0, "same": 2}           # the same revision is listed once
    assert fl.recheck(w["log"], OutcomeProvider()) == {"corrections": 2, "same": 0}  # R24-1 round 2 (5): a flip back is listed too


# ---------------------------------------------------------------------------------------------------------------- calibrate
def test_calibrate_scores_the_2026_weeks_with_the_2027_models_into_its_own_folder(tmp_path):
    clock = A.Clock("2027-01-03 12:00:00")
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    cal = fl.Calibration(tmp_path / "forward_log" / "calibration", clock=clock)
    weeks = [pd.Timestamp("2026-01-02") + pd.Timedelta(days=7 * k) for k in range(3)]
    h = fl.calibrate(cal, store, A.FakeProvider(), weeks, model_year=2027)
    assert cal.verify() == [] and cal.hash() == h
    s = pd.read_parquet(cal.scores_path)
    assert set(s["decision_date"]) == set(weeks) and set(s["run"]) == set(fl.RUNS) and set(s["horizon"]) == set(fl.HORIZONS)
    assert not [c for c in s.columns if c in fl.OUTCOME_WORDS]
    assert json.loads(cal.manifest_path.read_text(encoding="utf-8"))["last_week"] == str(weeks[-1].date())
    with pytest.raises(fl.Refused, match="already"):
        fl.calibrate(cal, store, A.FakeProvider(), weeks, model_year=2027)


def test_calibrate_refuses_when_the_models_fail_their_hash(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    f = tmp_path / "models" / "2027" / "h20_r0_s0.model"
    f.write_text(f.read_text(encoding="utf-8").replace("0.05", "0.06"), encoding="utf-8")
    cal = fl.Calibration(tmp_path / "cal", clock=A.Clock())
    with pytest.raises(fl.Refused, match="model"):
        fl.calibrate(cal, store, A.FakeProvider(), [pd.Timestamp("2026-01-02")], model_year=2027)
    assert not (tmp_path / "cal" / "scores.parquet").exists()


# ---------------------------------------------------------------------------------------------------------------- the CLI
def _cli():
    return _load("r24_cli", "../scripts/run_forward_log.py")


def test_cli_verify_chain_interim_and_judge_on_a_tmp_log(tmp_path, capsys):
    cli = _cli()
    log = A.mklog(tmp_path)
    A.add_week(log, "2027-01-08", "2027-01-11")
    assert cli.main(["--root", str(tmp_path / "log"), "verify-chain"]) == 0
    assert cli.main(["--root", str(tmp_path / "log"), "interim"]) == 0
    out = capsys.readouterr().out
    assert out.lower().count("interim, not a verdict") == 1 and "Weeks on file: 1" in out
    assert cli.main(["--root", str(tmp_path / "log"), "judge", "--horizon", "20"]) == 2
    assert "0 of 52" in capsys.readouterr().err + out
    next((tmp_path / "log" / "files").iterdir()).write_bytes(b"tampered")
    assert cli.main(["--root", str(tmp_path / "log"), "verify-chain"]) == 1


def test_cli_writes_the_head_file_only_when_asked_and_checks_it(tmp_path):
    cli = _cli()
    log = A.mklog(tmp_path)
    A.add_week(log, "2027-01-08", "2027-01-11")
    head = tmp_path / "head.txt"
    assert cli.main(["--root", str(tmp_path / "log"), "write-head", "--head", str(head)]) == 0
    assert head.read_text(encoding="utf-8").strip() == log.blocks()[-1]["block_hash"]
    assert cli.main(["--root", str(tmp_path / "log"), "verify-chain", "--head", str(head)]) == 0
    head.write_text("e" * 64, encoding="utf-8")
    assert cli.main(["--root", str(tmp_path / "log"), "verify-chain", "--head", str(head)]) == 1


def test_cli_decide_refusal_is_a_nonzero_exit_and_writes_nothing(tmp_path):
    cli = _cli()
    w = A.make_world(tmp_path)
    code = cli.main(["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal"),
                     "decide", "--date", str(T.date())], provider=A.FakeProvider(stale=True), loader=A.load_linear, cols=A.COLS,
                    clock=w["clock"], guard=None)
    assert code == 2 and A.after_go_live(w["log"]) == []


def test_cli_decide_with_a_good_world_writes_the_week(tmp_path):
    cli = _cli()
    w = A.make_world(tmp_path)
    code = cli.main(["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal"),
                     "decide", "--date", str(T.date())], provider=A.FakeProvider(), loader=A.load_linear, cols=A.COLS, clock=w["clock"], guard=None)
    assert code == 0 and [b["kind"] for b in A.after_go_live(w["log"])] == ["decision"]


def test_cli_decide_after_the_deadline_exits_3_and_records_missed(tmp_path):
    cli = _cli()
    w = A.make_world(tmp_path)
    w["clock"].set("2027-01-11 09:00:01")
    code = cli.main(["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal"),
                     "decide", "--date", str(T.date())], provider=A.FakeProvider(), loader=A.load_linear, cols=A.COLS, clock=w["clock"], guard=None)
    assert code == 3 and [b["kind"] for b in A.after_go_live(w["log"])] == ["missed"]


def test_cli_fit_models_has_no_force_option_and_refuses_a_second_fit(tmp_path):
    cli = _cli()
    args = ["--models", str(tmp_path / "models"), "fit-models", "--year", "2027"]
    with pytest.raises(SystemExit):
        cli.main(["--models", str(tmp_path / "models"), "fit-models", "--year", "2027", "--force"])
    kw = dict(trainer=A.trainer, training_panel=A.good_panel(), cols=A.COLS)
    assert cli.main(args, **kw, guard=None) == 0
    assert cli.main(args, **kw, guard=None) == 2
    assert fl.ModelStore(tmp_path / "models", cols=A.COLS).verify(2027) == []


def test_the_cli_never_builds_the_real_provider_for_the_read_only_commands(tmp_path, monkeypatch):
    cli = _cli()
    monkeypatch.setattr(cli, "M4Provider", lambda *a, **k: (_ for _ in ()).throw(AssertionError("real provider built")))
    log = A.mklog(tmp_path)
    A.add_week(log, "2027-01-08", "2027-01-11")
    for cmd in (["verify-chain"], ["interim"], ["judge", "--horizon", "60"]):
        cli.main(["--root", str(tmp_path / "log"), *cmd])


def test_config_has_the_forward_log_paths_and_they_sit_outside_the_old_paper_log():
    import config
    assert config.FORWARD_LOG_DIR == config.PROCESSED_DATA_DIR / "forward_log"
    assert "paper_log" not in str(config.FORWARD_LOG_DIR)
    assert config.FORWARD_LOG_HEAD_FILE.name == "forward_log_head.txt"


def test_mature_calibration_appends_each_week_once_after_it_matured(tmp_path):
    clock = A.Clock("2027-01-03 12:00:00")
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    cal = fl.Calibration(tmp_path / "cal", clock=clock)
    weeks = [pd.Timestamp("2026-01-02"), pd.Timestamp("2026-01-09")]
    fl.calibrate(cal, store, A.FakeProvider(), weeks, model_year=2027)
    prov = OutcomeProvider()
    clock.set("2027-02-01 12:00:00")
    assert fl.mature_calibration(cal, prov) == {"written": 0, "not_yet": 4, "already": 0}
    clock.set("2027-03-02 12:00:00")
    assert fl.mature_calibration(cal, prov) == {"written": 4, "not_yet": 0, "already": 0}
    assert fl.mature_calibration(cal, prov) == {"written": 0, "not_yet": 0, "already": 4}
    assert cal.verify() == [] and len(cal.frame().dropna(subset=["y_net"])) > 0


def test_the_log_s_own_weeks_reach_the_gate_only_with_their_matured_outcomes(tmp_path):
    w = A.make_world(tmp_path)
    A.run_decide(w)
    later = pd.Timestamp("2027-04-01")
    before = fl._log_rows(w["log"], later, 20, 0)
    assert len(before) == 30 and before["y_net"].isna().all() and before["matured_at"].isna().all()
    w["clock"].set("2027-03-01 20:00:00")
    fl.mature(w["log"], OutcomeProvider())
    after = fl._log_rows(w["log"], later, 20, 0)
    assert len(after) == 30 and (after["y_net"] == 0.01).all() and (after["matured_at"] == pd.Timestamp("2027-03-01")).all()
    assert all(len(p) == 3 for p in after["regime_posterior"])
    assert len(fl._log_rows(w["log"], T, 20, 0)) == 0          # a week is never its own calibration
