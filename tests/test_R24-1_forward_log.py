"""R24-1: the forward paper log of the frozen M4 model (docs/vanta/FORWARD_PREREG.md). Synthetic data only, tmp dirs only; no real data, no
real model fit. Each control has a test that fails without it (mutants in the R24-1 report)."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts import m4_inputs
from vanta import forward_log as fl
from vanta import m4

T = pd.Timestamp("2027-01-08")            # a Friday: the last session of its week
NEXT = pd.Timestamp("2027-01-11")         # the next session (Monday)
IST = fl.IST
GO_LIVE = pd.Timestamp("2027-01-04")     # the first Monday after go-live
SYMS = ["S1", "S2", "S3", "S4", "S5", "S6"]
RH = [(h, r) for h in fl.HORIZONS for r in fl.RUNS]


class Clock:
    def __init__(self, t="2027-01-09 12:00:00"):
        self.t = datetime.fromisoformat(t).replace(tzinfo=IST)

    def set(self, t):
        self.t = datetime.fromisoformat(t).replace(tzinfo=IST)

    def __call__(self):
        return self.t


def mklog(tmp_path, clock=None):
    return fl.ForwardLog(tmp_path / "log", clock=clock or Clock(), commit="c0ffee")


def week_frame(week, skip=()):
    rows = []
    for h, r in RH:
        if (h, r) in skip:
            continue
        for arm in fl.ARMS:
            for i, s in enumerate(SYMS):
                rows.append(dict(decision_date=pd.Timestamp(week), symbol=s, horizon=h, run=r, arm=arm, score=float(i + r), percentile=(i + 1) / 6,
                                 p_value=0.1 * (i + 1), published=(i == 5 and arm != "c"), abstained=False, age_only_fallback=False,
                                 state_missing=False, n_calibration=100, effective_n=50.0))
    return pd.DataFrame(rows)


def add_week(log, week, nxt, **kw):
    return log.append_decision(pd.Timestamp(week), week_frame(week, **kw), pd.Timestamp(nxt), model_hash="m" * 64, calibration_hash="c" * 64)


def outcome_frame(week, h, value=0.01):
    return pd.DataFrame({"decision_date": pd.Timestamp(week), "symbol": SYMS, "horizon": h, "y_net": value, "fill_status": "FILLED",
                         "entry_date": pd.Timestamp(week) + pd.Timedelta(days=3), "label_end_date": pd.Timestamp(week) + pd.Timedelta(days=30),
                         "matured_at": pd.Timestamp("2027-03-01")})


# ---------------------------------------------------------------------------------------------------------------- the M4 pins
def test_the_37_inputs_the_tuned_values_and_the_runs_are_m4s_own_objects():
    assert fl.M4_FEATURES is m4_inputs.M4_FEATURES and len(fl.M4_FEATURES) == 37
    assert fl.B1_PARAMS == {h: m4.B1_M4_PARAMS_BY_HORIZON[h] for h in (20, 60)}
    assert fl.B1_PARAMS[20]["depth"] == 4 and fl.B1_PARAMS[20]["l2_leaf_reg"] == 10.0
    assert fl.B1_PARAMS[60]["depth"] == 6 and fl.B1_PARAMS[60]["l2_leaf_reg"] == 3.0
    assert all(p["learning_rate"] == 0.08 for p in fl.B1_PARAMS.values())
    assert fl.RUNS == m4.RUNS and fl.HORIZONS == (20, 60) and fl.ARMS == ("a", "b", "c", "ungated")
    assert [fl.seeds(r) for r in fl.RUNS] == [m4.run_seeds(r) for r in m4.RUNS]


def test_the_module_does_not_import_or_compute_a_verdict_figure():
    src = Path(fl.__file__).read_text(encoding="utf-8")
    for name in ("realised_fdr", "fdr_by_year", "publication_rate", "go_criteria", "seed_mean_go", "weekly_block_bootstrap"):
        assert not re.search(rf"\b{name}\b", src), name


# ---------------------------------------------------------------------------------------------------------------- the chain
def test_a_chain_of_blocks_verifies(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    add_week(log, "2027-01-15", "2027-01-18")
    assert log.verify_chain() == []
    b = log.blocks()
    assert [x["seq"] for x in b] == [0, 1] and b[0]["prev_hash"] == "0" * 64 and b[1]["prev_hash"] == b[0]["block_hash"]
    assert b[0]["commit"] == "c0ffee" and b[0]["model_hash"] == "m" * 64 and b[0]["calibration_hash"] == "c" * 64
    assert b[0]["time_ist"].endswith("+05:30")


def _flip_one_byte(path, offset_from_end=40):
    data = bytearray(path.read_bytes())
    data[len(data) - offset_from_end] ^= 0x01
    path.write_bytes(bytes(data))


def test_one_byte_changed_in_a_block_is_detected(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    add_week(log, "2027-01-15", "2027-01-18")
    _flip_one_byte(log.root / "chain.jsonl", 300)
    assert log.verify_chain()


def test_one_byte_changed_in_a_data_file_is_detected(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    f = next((log.root / "files").iterdir())
    _flip_one_byte(f, 100)
    assert any("hash" in p for p in log.verify_chain())


def test_a_removed_block_a_removed_file_and_an_unlisted_file_are_detected(tmp_path):
    log = mklog(tmp_path)
    for w, n in (("2027-01-08", "2027-01-11"), ("2027-01-15", "2027-01-18"), ("2027-01-22", "2027-01-25")):
        add_week(log, w, n)
    lines = (log.root / "chain.jsonl").read_text(encoding="utf-8").splitlines()
    (log.root / "chain.jsonl").write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert log.verify_chain()
    (log.root / "chain.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert log.verify_chain() == []
    (log.root / "files" / "stray.parquet").write_bytes(b"x")
    assert any("not in the chain" in p for p in log.verify_chain())
    (log.root / "files" / "stray.parquet").unlink()
    next((log.root / "files").iterdir()).unlink()
    assert any("missing" in p for p in log.verify_chain())


def test_the_head_file_must_name_a_block_of_the_chain(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    head = tmp_path / "head.txt"
    log.write_head(head)
    assert log.verify_chain(head_file=head) == []
    add_week(log, "2027-01-15", "2027-01-18")
    assert log.verify_chain(head_file=head) == []          # the committed head is an earlier block: fine
    head.write_text("f" * 64 + "\n", encoding="utf-8")
    assert any("head" in p for p in log.verify_chain(head_file=head))


# ---------------------------------------------------------------------------------------------------------------- append-only
def test_a_week_cannot_be_written_twice(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    with pytest.raises(fl.WeekClosed):
        add_week(log, "2027-01-08", "2027-01-11")
    assert len(log.blocks()) == 1


def test_there_is_no_way_to_overwrite_a_file_or_delete_a_block(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    for name in ("delete", "remove", "rewrite", "update", "overwrite", "replace", "force", "fill_late"):
        assert not [a for a in dir(log) if name in a.lower()], name
    target = next((log.root / "files").iterdir())
    with pytest.raises(fl.Refused):
        log._write_file(target.name, b"other")


# ---------------------------------------------------------------------------------------------------------------- the deadline
def test_a_decision_at_exactly_0900_ist_is_accepted(tmp_path):
    clock = Clock("2027-01-11 09:00:00")
    log = mklog(tmp_path, clock)
    add_week(log, "2027-01-08", "2027-01-11")
    assert [b["kind"] for b in log.blocks()] == ["decision"]


def test_a_decision_at_0900_01_ist_is_refused_and_the_week_is_missed(tmp_path):
    clock = Clock("2027-01-11 09:00:01")
    log = mklog(tmp_path, clock)
    with pytest.raises(fl.LateRefused):
        add_week(log, "2027-01-08", "2027-01-11")
    (b,) = log.blocks()
    assert b["kind"] == "missed" and b["week"] == "2027-01-08" and "deadline" in b["meta"]["reason"]
    with pytest.raises(fl.WeekClosed):                       # a MISSED week cannot be filled, on time or not
        clock.set("2027-01-09 12:00:00")
        add_week(log, "2027-01-08", "2027-01-11")


def test_the_deadline_is_09_in_ist_not_in_the_machines_zone(tmp_path):
    utc = datetime.fromisoformat("2027-01-11 03:29:59+00:00")            # = 08:59:59 IST
    log = mklog(tmp_path, lambda: utc)
    add_week(log, "2027-01-08", "2027-01-11")
    late = datetime.fromisoformat("2027-01-11 03:30:01+00:00")           # = 09:00:01 IST
    log2 = mklog(tmp_path / "b", lambda: late)
    with pytest.raises(fl.LateRefused):
        add_week(log2, "2027-01-08", "2027-01-11")


def test_a_week_cannot_be_marked_missed_while_it_can_still_be_decided(tmp_path):
    log = mklog(tmp_path, Clock("2027-01-10 12:00:00"))
    with pytest.raises(fl.Refused):
        log.record_missed(T, NEXT, "no reason")
    log.clock.set("2027-01-11 09:00:01")
    log.record_missed(T, NEXT, "inputs stale")
    assert log.blocks()[0]["meta"]["reason"] == "inputs stale"
    with pytest.raises(fl.WeekClosed):
        log.record_missed(T, NEXT, "again")


def test_a_week_with_one_run_missing_is_on_file_but_does_not_count(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    add_week(log, "2027-01-15", "2027-01-18", skip={(60, 3)})
    assert [b["meta"]["complete"] for b in log.blocks()] == [True, False]
    assert log.counted_weeks() == [pd.Timestamp("2027-01-08")]


def test_a_decision_file_has_no_outcome_field(tmp_path):
    log = mklog(tmp_path)
    for bad in ("y_net", "outcome", "label_end_date", "fill_status", "realised_return", "hit"):
        f = week_frame("2027-01-08")
        f[bad] = 1.0
        with pytest.raises(fl.Refused, match="outcome"):
            log.append_decision(T, f, NEXT, model_hash="m" * 64, calibration_hash="c" * 64)
    assert log.blocks() == []


# ---------------------------------------------------------------------------------------------------------------- outcomes
def test_an_outcome_before_it_matured_is_refused(tmp_path):
    log = mklog(tmp_path, Clock("2027-02-26 20:00:00"))
    add_week(log, "2027-01-08", "2027-01-11") if False else None
    log.clock.set("2027-01-09 12:00:00")
    add_week(log, "2027-01-08", "2027-01-11")
    log.clock.set("2027-02-26 20:00:00")
    with pytest.raises(fl.Refused, match="matured"):
        log.append_outcome(T, 20, outcome_frame("2027-01-08", 20))
    log.clock.set("2027-03-01 20:00:00")
    log.append_outcome(T, 20, outcome_frame("2027-01-08", 20))
    assert log.blocks()[-1]["kind"] == "outcome" and log.verify_chain() == []


def test_an_outcome_cannot_be_rewritten_and_a_correction_goes_elsewhere(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    log.clock.set("2027-03-02 12:00:00")
    log.append_outcome(T, 20, outcome_frame("2027-01-08", 20))
    with pytest.raises(fl.Refused, match="already"):
        log.append_outcome(T, 20, outcome_frame("2027-01-08", 20, value=0.5))
    log.append_correction(T, 20, outcome_frame("2027-01-08", 20, value=0.5), note="data revised")
    kinds = [b["kind"] for b in log.blocks()]
    assert kinds == ["decision", "outcome", "correction"] and log.verify_chain() == []
    assert log.counted_weeks() == [T] and log.matured_counted_weeks(20) == [T]


def test_an_outcome_for_a_week_that_is_not_on_file_or_was_missed_is_refused(tmp_path):
    log = mklog(tmp_path, Clock("2027-03-02 12:00:00"))
    with pytest.raises(fl.Refused):
        log.append_outcome(T, 20, outcome_frame("2027-01-08", 20))
    log.clock.set("2027-01-11 10:00:00")
    log.record_missed(T, NEXT, "stale")
    log.clock.set("2027-03-02 12:00:00")
    with pytest.raises(fl.Refused):
        log.append_outcome(T, 20, outcome_frame("2027-01-08", 20))


# ---------------------------------------------------------------------------------------------------------------- interim and judge
def _populate(log, n_weeks, matured=True, skip_week=None):
    day = pd.Timestamp("2027-01-08")
    weeks = []
    for k in range(n_weeks):
        w = day + pd.Timedelta(days=7 * k)
        log.clock.set(f"{(w + pd.Timedelta(days=3)).date()} 08:00:00")
        add_week(log, str(w.date()), str((w + pd.Timedelta(days=3)).date()), skip={(60, 3)} if k == skip_week else ())
        weeks.append(w)
    if matured:
        log.clock.set("2029-01-01 12:00:00")
        for w in weeks:
            for h in fl.HORIZONS:
                log.append_outcome(w, h, outcome_frame(str(w.date()), h).assign(matured_at=pd.Timestamp("2027-06-01")))
    return weeks


def test_interim_is_counts_only_headed_not_a_verdict_and_ignores_outcome_values(tmp_path):
    log = mklog(tmp_path)
    _populate(log, 3)
    log.clock.set("2027-02-01 12:00:00")
    before = fl.interim(log)
    assert before.splitlines()[0].lower().startswith("interim, not a verdict")
    for f in (log.root / "files").glob("*outcome*"):
        pd.DataFrame({"y_net": [np.nan, 1e9]}).to_parquet(f)               # poisoned values; interim must not open them
    assert fl.interim(log) == before
    assert log.verify_chain()                                              # verify-chain does notice
    low = before.lower()
    for word in ("fdr", "hit rate", "net return", "go/no-go"):
        assert word not in low.replace("no fdr", "")
    assert "weeks on file: 3" in low and "missed weeks: 0" in low and "matured outcomes: 6" in low


def test_interim_lists_missed_weeks_with_reasons_and_publications(tmp_path):
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    log.clock.set("2027-01-19 10:00:00")
    log.record_missed(pd.Timestamp("2027-01-15"), pd.Timestamp("2027-01-18"), "prices after T on disk")
    text = fl.interim(log)
    assert "missed weeks: 1" in text.lower() and "prices after T on disk" in text
    assert re.search(r"arm a.*h20.*\b5\b", text.lower().replace("\n", " ")) or "published" in text.lower()


def test_judge_refuses_before_52_matured_counted_weeks(tmp_path):
    log = mklog(tmp_path)
    _populate(log, 51)
    with pytest.raises(fl.Refused, match="51"):
        fl.judge(log, 20)


def test_judge_with_52_matured_weeks_still_only_refuses_the_report_is_a_later_task(tmp_path):
    log = mklog(tmp_path)
    _populate(log, 52)
    with pytest.raises(fl.Refused, match="later task"):
        fl.judge(log, 20)


def test_an_incomplete_week_does_not_count_toward_the_52(tmp_path):
    log = mklog(tmp_path)
    _populate(log, 52, skip_week=10)
    for h in fl.HORIZONS:                    # FORWARD_PREREG section 4: all five runs at BOTH horizons, so it counts for neither
        with pytest.raises(fl.Refused, match="51"):
            fl.judge(log, h)


# ---------------------------------------------------------------------------------------------------------------- models
COLS = ["f1", "f2"]


def good_panel():
    return pd.DataFrame({"decision_date": pd.date_range("2022-01-07", periods=5, freq="7D"), "symbol": "S1", "f1": [1.0, 2, 3, 4, 5],
                         "f2": [0.1, np.nan, 0.3, 0.4, 0.5]})


def trainer(h, r, seed, dest):
    dest.write_text(json.dumps({"w": [seed + 1, 0.0], "h": h, "r": r}), encoding="utf-8")


def test_fit_models_writes_50_files_and_a_manifest_with_hashes(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=COLS)
    h = store.fit(2027, trainer, good_panel())
    man = json.loads((tmp_path / "models" / "2027" / "manifest.json").read_text(encoding="utf-8"))
    assert len(man["files"]) == 50 and all(re.fullmatch(r"[0-9a-f]{64}", v) for v in man["files"].values())
    assert {f"h{h_}_r{r}_s{s}.model" for h_ in (20, 60) for r in range(5) for s in fl.seeds(r)} == set(man["files"])
    assert store.verify(2027) == [] and store.model_hash(2027) == h


def test_models_are_never_refit(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=COLS)
    store.fit(2027, trainer, good_panel())
    with pytest.raises(fl.Refused, match="already"):
        store.fit(2027, trainer, good_panel())
    with pytest.raises(TypeError):
        store.fit(2027, trainer, good_panel(), force=True)


def test_fit_refuses_an_input_that_is_empty_over_the_training_panel(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=COLS)
    panel = good_panel().assign(f2=np.nan)
    with pytest.raises(fl.Refused, match="f2"):
        store.fit(2027, trainer, panel)
    assert not (tmp_path / "models" / "2027").exists()


def test_a_changed_model_file_or_manifest_is_detected(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=COLS)
    store.fit(2027, trainer, good_panel())
    assert store.verify(2027) == []
    f = tmp_path / "models" / "2027" / "h20_r0_s0.model"
    f.write_text(f.read_text(encoding="utf-8").replace("1", "2", 1), encoding="utf-8")
    assert any("h20_r0_s0" in p for p in store.verify(2027))


# ---------------------------------------------------------------------------------------------------------------- calibration
def cal_scores(n_weeks=60):
    rows = []
    rng = np.random.default_rng(3)
    start = pd.Timestamp("2026-01-02")
    for k in range(n_weeks):
        d = start + pd.Timedelta(days=7 * k)
        for h in fl.HORIZONS:
            for r in fl.RUNS:
                for i, s in enumerate(SYMS * 5):
                    rows.append(dict(decision_date=d, symbol=f"{s}{i}", horizon=h, run=r, b1=float(rng.normal()),
                                     regime_posterior=[0.7, 0.2, 0.1], hmm_version="v"))
    return pd.DataFrame(rows)


def test_the_calibration_folder_is_separate_and_hashed_before_any_decision(tmp_path):
    cal = fl.Calibration(tmp_path / "cal", clock=Clock())
    h = cal.build(cal_scores(4), last_week=pd.Timestamp("2026-12-25"))
    assert cal.verify() == [] and cal.hash() == h
    with pytest.raises(fl.Refused, match="already"):
        cal.build(cal_scores(4), last_week=pd.Timestamp("2026-12-25"))
    cal.scores_path.write_bytes(cal.scores_path.read_bytes()[:-3])
    assert cal.verify()


def test_calibration_outcomes_append_once_and_never_before_they_mature(tmp_path):
    cal = fl.Calibration(tmp_path / "cal", clock=Clock("2026-12-31 12:00:00"))
    cal.build(cal_scores(2), last_week=pd.Timestamp("2026-01-09"))
    first = cal_scores(2).iloc[:3][["decision_date", "symbol", "horizon"]].drop_duplicates()
    out = first.assign(y_net=0.02, fill_status="FILLED", matured_at=pd.Timestamp("2027-02-01"))
    with pytest.raises(fl.Refused, match="matured"):
        cal.append_outcomes(out)
    cal.clock.set("2027-02-02 12:00:00")
    cal.append_outcomes(out)
    with pytest.raises(fl.Refused, match="already"):
        cal.append_outcomes(out.assign(y_net=0.5))
    assert cal.verify() == []


def test_calibration_code_has_no_fdr_return_or_publication_figure():
    names = [n for n in dir(fl.Calibration) if not n.startswith("__")]
    assert not [n for n in names if re.search(r"fdr|return|publication|hit|verdict", n.lower())], names


# ---------------------------------------------------------------------------------------------------------------- decide
class FakeProvider:
    def __init__(self, last_price=T, universe=True, features=None, stale=False, calendar=None):
        self.last_price, self.universe, self.stale = pd.Timestamp(last_price), universe, stale
        self._features = features
        self.calendar = pd.DatetimeIndex(calendar) if calendar is not None else pd.bdate_range("2026-12-01", "2028-02-29")
        self.names = []

    def sessions(self, upto=None):
        return self.calendar

    def last_price_date(self):
        return self.last_price

    def universe_available(self, year):
        return self.universe

    def inputs_fresh(self, T):
        return not self.stale

    def features(self, T, h):
        if self._features is not None:
            return self._features
        rng = np.random.default_rng(int(T.value % 1000) + h)
        syms = [f"{s}{i}" for i, s in enumerate(SYMS * 5)]
        return pd.DataFrame({"symbol": syms, "f1": rng.normal(size=len(syms)), "f2": rng.normal(size=len(syms))})

    def regime(self, T, h):
        return [0.7, 0.2, 0.1], "v"


class LinearModel:
    def __init__(self, w):
        self.w = np.asarray(w, float)

    def predict(self, X):
        return np.asarray(X, float)[:, :len(self.w)] @ self.w


def load_linear(path):
    return LinearModel(json.loads(Path(path).read_text(encoding="utf-8"))["w"])


def make_world(tmp_path):
    clock = Clock("2027-01-09 12:00:00")
    store = fl.ModelStore(tmp_path / "models", cols=COLS, loader=load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), good_panel())
    cal = fl.Calibration(tmp_path / "cal", clock=clock)
    cal.build(cal_scores(52), last_week=pd.Timestamp("2026-12-25"))
    out = cal_scores(52)[["decision_date", "symbol", "horizon"]].drop_duplicates()
    out = out.assign(y_net=np.random.default_rng(1).normal(0.0, 0.05, len(out)), fill_status="FILLED",
                     matured_at=out["decision_date"] + pd.Timedelta(days=100))
    clock.set("2027-06-01 12:00:00")
    cal.append_outcomes(out)
    clock.set("2027-01-09 12:00:00")
    log = fl.ForwardLog(tmp_path / "log", clock=clock, commit="c0ffee")
    clock.set("2027-01-04 08:00:00")                 # go-live is never backdated: recorded on its own morning
    log.record_go_live(GO_LIVE)
    clock.set("2027-01-09 12:00:00")
    return dict(clock=clock, store=store, cal=cal, log=log, tmp=tmp_path)


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path)


def after_go_live(log):
    """The blocks of a make_world log without its go-live setting block."""
    return [b for b in log.blocks() if b["kind"] != "golive"]


def run_decide(w, provider=None, **kw):
    return fl.decide(T, log=w["log"], provider=provider or FakeProvider(), models=w["store"], calibration=w["cal"], **kw)


def test_decide_writes_every_candidate_for_every_run_arm_and_horizon_with_no_outcome(world):
    block = run_decide(world)
    assert block["kind"] == "decision" and block["meta"]["complete"] is True
    frame = world["log"].read_decision(T)
    assert set(zip(frame["horizon"], frame["run"], frame["arm"])) == {(h, r, a) for h, r in RH for a in fl.ARMS}
    assert frame.groupby(["horizon", "run", "arm"]).size().eq(30).all()
    for c in ("score", "percentile", "p_value", "published", "abstained", "age_only_fallback", "state_missing", "n_calibration", "effective_n"):
        assert c in frame.columns
    assert not [c for c in frame.columns if c in fl.OUTCOME_WORDS]
    assert world["log"].verify_chain() == [] and world["log"].counted_weeks() == [T]
    assert block["model_hash"] == world["store"].model_hash(2027) and block["calibration_hash"] == world["cal"].hash()


def test_decide_scores_with_the_mean_of_the_five_seed_models_of_the_run(world):
    run_decide(world)
    f = world["log"].read_decision(T)
    feats = FakeProvider().features(T, 20).set_index("symbol")
    r = 2
    w = np.mean([[(s + 1) * 0.1, 0.05] for s in fl.seeds(r)], axis=0)
    expect = feats[COLS].to_numpy() @ w
    got = f[(f["horizon"] == 20) & (f["run"] == r) & (f["arm"] == "a")].set_index("symbol").loc[feats.index, "score"].to_numpy()
    assert np.allclose(got, expect)


def test_decide_refuses_when_prices_after_T_are_on_disk(world):
    with pytest.raises(fl.Refused, match="after"):
        run_decide(world, FakeProvider(last_price=T + pd.Timedelta(days=3)))
    assert after_go_live(world["log"]) == []


def test_decide_refuses_a_stale_or_empty_input(world):
    with pytest.raises(fl.Refused, match="stale"):
        run_decide(world, FakeProvider(stale=True))
    with pytest.raises(fl.Refused, match="stale"):
        run_decide(world, FakeProvider(last_price=T - pd.Timedelta(days=3)))
    empty = FakeProvider(features=pd.DataFrame({"symbol": [], "f1": [], "f2": []}))
    with pytest.raises(fl.Refused, match="empty"):
        run_decide(world, empty)
    allnan = FakeProvider(features=FakeProvider().features(T, 20).assign(f2=np.nan))
    with pytest.raises(fl.Refused, match="empty"):
        run_decide(world, allnan)
    assert after_go_live(world["log"]) == []


def test_decide_refuses_when_the_model_hash_or_the_calibration_hash_fails(world):
    f = world["tmp"] / "models" / "2027" / "h60_r4_s24.model"
    f.write_text(f.read_text(encoding="utf-8").replace("0.05", "0.06"), encoding="utf-8")
    with pytest.raises(fl.Refused, match="model"):
        run_decide(world)
    f.write_text(f.read_text(encoding="utf-8").replace("0.06", "0.05"), encoding="utf-8")
    world["cal"].scores_path.write_bytes(world["cal"].scores_path.read_bytes()[:-5])
    with pytest.raises(fl.Refused, match="calibration"):
        run_decide(world)
    assert after_go_live(world["log"]) == []


def test_decide_refuses_without_the_years_universe_file(world):
    with pytest.raises(fl.Refused, match="universe"):
        run_decide(world, FakeProvider(universe=False))


def test_decide_refuses_for_a_year_without_models(world):
    other = pd.Timestamp("2028-01-07")
    with pytest.raises(fl.Refused, match="models"):
        fl.decide(other, log=world["log"], provider=FakeProvider(last_price=other), models=world["store"], calibration=world["cal"])


def test_decide_never_writes_into_the_calibration_folder(world):
    before = {p: p.read_bytes() for p in (world["tmp"] / "cal").rglob("*") if p.is_file()}
    run_decide(world)
    after = {p: p.read_bytes() for p in (world["tmp"] / "cal").rglob("*") if p.is_file()}
    assert before == after
    assert not (world["tmp"] / "log").resolve().is_relative_to((world["tmp"] / "cal").resolve())


def test_decide_after_the_deadline_records_the_week_as_missed(world):
    world["clock"].set("2027-01-11 09:00:01")
    with pytest.raises(fl.LateRefused):
        run_decide(world)
    assert [b["kind"] for b in after_go_live(world["log"])] == ["missed"]


def test_the_gate_sees_only_calibration_rows_that_had_matured_by_T(world):
    """n_calibration never exceeds the calibration rows whose outcome had matured by T (matured_at <= T); later outcomes are invisible."""
    run_decide(world)
    a = world["log"].read_decision(T)
    frame = world["cal"].frame()
    matured = frame[(frame["horizon"] == 20) & (frame["run"] == 0) & (frame["matured_at"] <= T)]
    n = a[(a["horizon"] == 20) & (a["arm"] == "a")]["n_calibration"].dropna()
    assert n.max() > 0 and n.max() <= len(matured) < len(frame[(frame["horizon"] == 20) & (frame["run"] == 0)])


def test_a_block_with_a_forged_previous_hash_is_detected_even_if_its_own_hash_is_recomputed(tmp_path):
    """An attacker who edits block 1's prev_hash and recomputes its block hash and sequence still breaks the link to block 0."""
    log = mklog(tmp_path)
    add_week(log, "2027-01-08", "2027-01-11")
    add_week(log, "2027-01-15", "2027-01-18")
    lines = (log.root / "chain.jsonl").read_text(encoding="utf-8").splitlines()
    b = json.loads(lines[1])
    b["prev_hash"] = "f" * 64
    b["block_hash"] = fl._block_hash(b)
    (log.root / "chain.jsonl").write_text(lines[0] + "\n" + json.dumps(b, sort_keys=True) + "\n", encoding="utf-8")
    assert any("previous hash" in p for p in log.verify_chain())
