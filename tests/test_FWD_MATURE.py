"""FWD-MATURE: a week is due on the session after T + horizon; rows that never fill are final (y_net NaN) and do not hold it back; decide
needs adjusted prices that reach T. Synthetic bars, M4's own label code (M4Provider.outcomes), tmp dirs only."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from scripts import report_nel_coverage, run_m1b
from scripts import run_forward_log as rfl
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("r24_core_for_fwd", ROOT / "tests" / "test_R24-1_forward_log.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

H = 20
ALL = pd.bdate_range("2026-09-01", "2027-06-30")
T = pd.Timestamp("2027-01-08")
P = ALL.get_loc(T)                                   # T + 20 sessions = ALL[P + 20]; the week is due on ALL[P + 21]
NAMES = ["FULL", "LOCKUP", "GAP", "HALT", "LOCKDOWN", "LATE"]


class Provider(rfl.M4Provider):
    def __init__(self, work, last):
        super().__init__(work_dir=work)
        self._sessions = ALL[ALL <= last]


def write_symbol(adjusted, circuits, name, last):
    dates = ALL[ALL <= last]
    n = np.arange(len(dates), dtype=float)
    close = 100 + 0.1 * n
    df = pd.DataFrame({"DATE": dates, "OPEN": close - 0.05, "HIGH": close + 1.0, "LOW": close - 1.0, "CLOSE": close, "VOLUME": 1000.0})
    up, down = pd.Series(0.0, index=dates), pd.Series(0.0, index=dates)
    if name == "LOCKUP" and last >= ALL[P + 1]:
        df.loc[df["DATE"] == ALL[P + 1], "OPEN"] = df.loc[df["DATE"] == ALL[P + 1], "HIGH"]
        up[ALL[P + 1]] = 1.0
    if name == "LOCKDOWN" and last >= ALL[P + H]:
        df.loc[df["DATE"] == ALL[P + H], "CLOSE"] = df.loc[df["DATE"] == ALL[P + H], "LOW"]
        down[ALL[P + H]] = 1.0
    if name == "GAP":
        df = df[df["DATE"] != ALL[P + 1]]
    if name == "HALT":
        df = df[df["DATE"] <= ALL[P + 5]]
    if name == "LATE":
        df = df[(df["DATE"] < ALL[P + H]) | (df["DATE"] >= ALL[P + H + 3])]
    for c in ("OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"):
        df["ADJ_" + c] = df[c]
    df.to_parquet(adjusted / f"{name}.parquet", index=False)
    pd.DataFrame({"date": dates, "is_missing_circuit_hits": False, "hit_upper_circuit": up.to_numpy(),
                  "hit_lower_circuit": down.to_numpy()}).to_parquet(circuits / f"{name}.parquet", index=False)


@pytest.fixture
def world(tmp_path, monkeypatch):
    # synthetic folders have no refresh record; the record gate has its own tests (tests/test_DECIDE_GATE.py)
    monkeypatch.setattr(rfl.M4Provider, "require_refresh", lambda self, *a, **k: [])
    adjusted, circuits, universe = (tmp_path / n for n in ("adjusted", "circuits", "universe"))
    for d in (adjusted, circuits, universe):
        d.mkdir()
    for mod in (config, report_nel_coverage):
        monkeypatch.setattr(mod, "ADJUSTED_PRICES_DIR", adjusted)
        monkeypatch.setattr(mod, "CIRCUIT_FEATURES_DIR", circuits)
    monkeypatch.setattr(config, "UNIVERSE_DIR", universe)
    monkeypatch.setattr(run_m1b, "build_candidates", lambda dates, cliff: pd.DataFrame(
        {"decision_date": dates[0], "symbol": NAMES, "liquidity_rank": 10}))
    counter = iter(range(1000))

    def at(sessions_to, bars_to=None):
        for n in NAMES:
            write_symbol(adjusted, circuits, n, pd.Timestamp(bars_to if bars_to is not None else sessions_to))
        return Provider(tmp_path / f"work{next(counter)}", pd.Timestamp(sessions_to))

    return at


def add_week(log, symbols):
    frame = A.week_frame(T)
    frame = frame[frame["symbol"].isin(A.SYMS[:1])]
    frame = pd.concat([frame.assign(symbol=s) for s in symbols], ignore_index=True)
    return log.append_decision(T, frame, ALL[P + 1], model_hash="m" * 64, calibration_hash="c" * 64)


def test_the_week_is_not_due_one_session_early(world):
    assert world(ALL[P + H]).outcomes(T, H) is None


def test_rows_that_never_fill_do_not_hold_the_week_back(world):
    got = world(ALL[P + H + 1]).outcomes(T, H).set_index("symbol")
    assert got["fill_status"].to_dict() == {"FULL": "FILLED", "LOCKUP": "NO_FILL_UPPER_LOCK", "GAP": "NO_FILL_NO_TRADE",
                                            "HALT": "NO_DATA", "LOCKDOWN": "FILLED", "LATE": "NO_DATA"}
    # entered and no exit: named, not final. Never filled: final.
    open_ = got[got["unresolved"].notna()]
    assert sorted(open_.index) == ["HALT", "LATE"] and (open_["waited_sessions"] == 0).all()
    assert str(ALL[P + 5].date()) in open_.loc["HALT", "unresolved"]
    never = got[got["fill_status"] != "FILLED"]
    assert never["y_net"].isna().all() and never["matured_at"].isna().all()
    assert got.loc["FULL", "matured_at"] == ALL[P + H + 1] and (got["due_date"] == ALL[P + H + 1]).all()
    # the pre-registered hold label sells at the horizon close, lower lock or not: M4's own label, unchanged
    assert got.loc["LOCKDOWN", "label_end_date"] == ALL[P + H] and got.loc["LOCKDOWN", "exit_kind"] == "NORMAL"
    assert np.isfinite(got.loc[["FULL", "LOCKDOWN"], "y_net"]).all()


def test_a_stock_that_trades_again_is_sold_at_its_first_close(world):
    first = world(ALL[P + H + 3]).outcomes(T, H).set_index("symbol")          # sold at the newest session: one more session
    assert "newest session" in first.loc["LATE", "unresolved"] and pd.isna(first.loc["LATE", "y_net"])
    got = world(ALL[P + H + 4]).outcomes(T, H).set_index("symbol")
    late = got.loc["LATE"]
    assert late["exit_kind"] == "FIRST_CLOSE_AFTER_HALT" and late["label_end_date"] == ALL[P + H + 3]
    assert late["matured_at"] == ALL[P + H + 4] and pd.isna(late["unresolved"]) and np.isfinite(late["y_net"])


def test_stale_adjusted_prices_never_turn_into_no_data(world):
    assert world(ALL[P + H + 1], bars_to=ALL[P + H - 1]).outcomes(T, H) is None


def _without(monkeypatch, *names):
    monkeypatch.setattr(run_m1b, "build_candidates", lambda dates, cliff: pd.DataFrame(
        {"decision_date": dates[0], "symbol": [n for n in NAMES if n not in names], "liquidity_rank": 10}))


def test_the_log_takes_the_week_once_and_shows_its_counts(world, tmp_path, monkeypatch):
    _without(monkeypatch, "HALT", "LATE")
    clock = A.Clock("2027-01-09 12:00:00")
    log = A.mklog(tmp_path, clock)
    add_week(log, ["FULL", "LOCKUP", "GAP", "LOCKDOWN"])
    frame = world(ALL[P + H + 1]).outcomes(T, H)
    clock.set(f"{ALL[P + H].date()} 20:00:00")
    with pytest.raises(fl.Refused, match="matured"):
        log.append_outcome(T, H, frame)
    clock.set(f"{ALL[P + H + 1].date()} 20:00:00")
    log.append_outcome(T, H, frame)
    meta = log.blocks()[-1]["meta"]
    assert meta["fill_status"] == {"FILLED": 2, "NO_FILL_NO_TRADE": 1, "NO_FILL_UPPER_LOCK": 1} and meta["complete"]
    assert log.matured_counted_weeks(H) == [T] and log.verify_chain() == []
    assert log.read_outcome(T, H)["y_net"].isna().sum() == 2
    with pytest.raises(fl.Refused, match="never rewritten"):
        log.append_outcome(T, H, frame.iloc[:1])


def test_the_judged_log_takes_the_resolved_rows_and_names_the_rest(world, tmp_path, monkeypatch):
    _without(monkeypatch, "LATE")
    clock = A.Clock("2027-01-09 12:00:00")
    log = A.mklog(tmp_path, clock)
    add_week(log, ["FULL", "LOCKUP", "GAP", "HALT", "LOCKDOWN"])
    monkeypatch.setattr(fl, "HORIZONS", (H,))
    provider = world(ALL[P + H + 3])
    clock.set(f"{ALL[P + H + 3].date()} 20:00:00")
    with pytest.raises(fl.Refused, match="HALT"):
        log.append_outcome(T, H, provider.outcomes(T, H))
    got = fl.mature(log, provider)
    (w,) = got["waiting"]
    assert (w["week"], w["horizon"], w["symbol"], w["sessions_waited"]) == (str(T.date()), H, "HALT", 2) and "no bar" in w["reason"]
    assert got["written"] == 1 and sorted(log.read_outcome(T, H)["symbol"]) == ["FULL", "GAP", "LOCKDOWN", "LOCKUP"]
    assert log.pending_symbols(T, H) == ["HALT"] and log.matured_counted_weeks(H) == [] and fl.open_trades(log, H) == [(T, "HALT")]
    assert "Matured outcomes: 0" in fl.interim(log)
    with pytest.raises(fl.Refused, match="open trades: 2027-01-08 HALT"):
        fl.judge(log, H)
    rows = fl._log_rows(log, pd.Timestamp("2027-03-05"), H, fl.RUNS[0]).set_index("symbol")          # the gate's pool
    assert rows.loc["HALT", "fill_status"] == "PENDING" and pd.isna(rows.loc["HALT", "matured_at"]) and rows["y_net"].notna().sum() == 2


def test_a_week_is_due_and_stale_prices_wait(world):
    assert world(ALL[P + H + 1], bars_to=ALL[P + H]).outcomes(T, H) is None


def test_a_terminal_value_resolves_the_row_as_in_m4(world, monkeypatch):
    from vanta import labels as L
    _without(monkeypatch, "LATE")
    provider = world(ALL[P + H + 1])
    px = pd.read_parquet(config.ADJUSTED_PRICES_DIR / "HALT.parquet")
    monkeypatch.setattr(L, "load_terminal_values", lambda *a, **k: {"HALT": (ALL[P + 5], float(px["ADJ_CLOSE"].iloc[-1]))})
    got = provider.outcomes(T, H).set_index("symbol")
    assert got.loc["HALT", "fill_status"] == "FILLED" and got.loc["HALT", "label_end_date"] == ALL[P + 5]
    assert got.loc["HALT", "exit_kind"] == "DELISTED" and got["unresolved"].isna().all() and np.isfinite(got.loc["HALT", "y_net"])


def test_an_open_trade_is_never_cut_at_20_sessions_and_sells_at_its_first_close_however_late(world, monkeypatch):
    got = world(ALL[P + H + 45]).outcomes(T, H).set_index("symbol")
    assert "no exit" in got.loc["HALT", "unresolved"] and pd.isna(got.loc["HALT", "y_net"])
    real = write_symbol

    def back_late(adjusted, circuits, name, last):
        real(adjusted, circuits, name, last)
        if name == "LATE":
            df = pd.read_parquet(adjusted / "LATE.parquet")
            df[(df["DATE"] < ALL[P + H]) | (df["DATE"] >= ALL[P + H + 33])].to_parquet(adjusted / "LATE.parquet", index=False)
    monkeypatch.setitem(globals(), "write_symbol", back_late)
    late = world(ALL[P + H + 40]).outcomes(T, H).set_index("symbol").loc["LATE"]
    assert late["exit_kind"] == "FIRST_CLOSE_AFTER_HALT" and late["label_end_date"] == ALL[P + H + 33]


def test_the_verdict_alone_closes_open_trades_and_counts_them_as_a_total_loss(world):
    assert fl.VERDICT_WAIT_SESSIONS == 20
    provider = world(ALL[P + H + 21])
    frame = provider.outcomes(T, H, close_open=True)
    halt = frame.set_index("symbol").loc["HALT"]
    assert halt["exit_kind"] == "UNRESOLVED_EXIT" and halt["label_end_date"] == ALL[P + 5]
    entry, last = 100 + 0.1 * (P + 1) - 0.05, 100 + 0.1 * (P + 5)
    assert last / entry - 1 - 0.02 < halt["y_net"] < last / entry - 1                          # costs and impact taken
    lost = fl.total_loss(frame).set_index("symbol")
    assert lost.loc["HALT", "y_net"] == pytest.approx(-1.0 - halt["cost_entry"] - halt["impact_rt"] / 2)
    assert halt["cost_entry"] > 0 and halt["impact_rt"] > 0
    assert lost.loc["FULL", "y_net"] == frame.set_index("symbol").loc["FULL", "y_net"]
    assert [fl.both_go(a, b) for a, b in [(True, True), (True, False), (False, True), (False, False)]] == [True, False, False, False]


def test_missing_inputs_that_never_made_a_trade_are_final(world, monkeypatch):
    provider = world(ALL[P + H + 1])
    real = report_nel_coverage.load_symbol

    def no_atr(symbol):
        got = real(symbol)
        return got if symbol != "FULL" else (got[0], got[1] * np.nan, *got[2:])
    monkeypatch.setattr(report_nel_coverage, "load_symbol", no_atr)
    got = provider.outcomes(T, H).set_index("symbol")
    assert got.loc["FULL", "fill_status"] == "NO_DATA" and pd.isna(got.loc["FULL", "unresolved"])


def test_a_week_in_which_nothing_filled_is_not_pending_for_ever(tmp_path):
    clock = A.Clock("2027-01-09 12:00:00")
    log = A.mklog(tmp_path, clock)
    add_week(log, A.SYMS)
    frame = A.outcome_frame(T, H, value=np.nan).assign(fill_status="NO_DATA", matured_at=pd.NaT, due_date=ALL[P + H + 1])
    clock.set(f"{ALL[P + H].date()} 20:00:00")
    with pytest.raises(fl.Refused, match="matured"):
        log.append_outcome(T, H, frame)
    clock.set(f"{ALL[P + H + 1].date()} 20:00:00")
    log.append_outcome(T, H, frame)


def test_calibration_appends_the_resolved_rows_and_keeps_the_others_pending(world, tmp_path):
    clock = A.Clock("2026-12-31 12:00:00")
    cal = fl.Calibration(tmp_path / "cal", clock=clock)
    names = NAMES
    scores = pd.DataFrame({"decision_date": T, "symbol": names, "horizon": H, "run": fl.RUNS[0], "b1": 1.0,
                           "regime_posterior": [[1.0, 0.0, 0.0]] * len(names), "hmm_version": "v"})
    cal.build(scores, last_week=T)
    clock.set(f"{ALL[P + H + 1].date()} 20:00:00")
    got = fl.mature_calibration(cal, world(ALL[P + H + 1]))
    assert got["written"] == 1 and got["not_yet"] == 0 and sorted(w["symbol"] for w in got["waiting"]) == ["HALT", "LATE"]
    frame = cal.frame().set_index("symbol")
    assert sorted(frame.index[frame["fill_status"] == "PENDING"]) == ["HALT", "LATE"]
    assert frame["y_net"].notna().sum() == 2 and cal.verify() == []
    again = fl.mature_calibration(cal, world(ALL[P + H + 1]))
    assert again["written"] == 0 and again["not_yet"] == 1
    clock.set(f"{ALL[P + H + 4].date()} 20:00:00")
    got = fl.mature_calibration(cal, world(ALL[P + H + 4]))
    assert got["written"] == 1 and [w["symbol"] for w in got["waiting"]] == ["HALT"]
    line = json.loads(cal.index_path.read_text(encoding="utf-8").splitlines()[-1])
    assert line["rows"] == 1 and line["fill_status"] == {"FILLED": 1} and line["exit_kinds"] == {"FIRST_CLOSE_AFTER_HALT": 1}
    clock.set(f"{ALL[P + H + 40].date()} 20:00:00")
    got = fl.mature_calibration(cal, world(ALL[P + H + 40]))
    assert got["written"] == 0 and [w["symbol"] for w in got["waiting"]] == ["HALT"] and cal.verify() == []          # never closed here


def test_inputs_are_fresh_only_when_the_adjusted_prices_reach_T(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", tmp_path)
    provider = rfl.M4Provider(work_dir=tmp_path / "w")
    assert not provider.inputs_fresh(T)
    pd.DataFrame({"DATE": ALL[ALL < T]}).to_parquet(tmp_path / "AAA.parquet")
    assert not provider.inputs_fresh(T)
    pd.DataFrame({"DATE": ALL[ALL <= T]}).to_parquet(tmp_path / "BBB.parquet")
    assert provider.inputs_fresh(T)


def test_a_week_with_no_filled_row_is_due_on_the_same_day_as_any_other(world, monkeypatch):
    early = world(ALL[P + H])
    monkeypatch.setattr(run_m1b, "build_candidates", lambda dates, cliff: pd.DataFrame(
        {"decision_date": dates[0], "symbol": ["LOCKUP", "GAP", "HALT"], "liquidity_rank": 10}))
    assert early.outcomes(T, H) is None
    got = world(ALL[P + H + 1]).outcomes(T, H)
    assert got["y_net"].isna().all() and (got["due_date"] == ALL[P + H + 1]).all()


# ---- the rehearsal the owner asks for: decide -> mature -> verdict; locked, suspended and back, suspended for good, delisted
class Rehearsal(Provider):
    def __init__(self, work, last, names):
        super().__init__(work, last)
        self.names = names

    def last_price_date(self):
        return self._sessions[-1]

    def inputs_fresh(self, T):
        return True

    def universe_available(self, year):
        return True

    def features(self, T, h):
        rng = np.random.default_rng(h)
        return pd.DataFrame({"symbol": self.names, "f1": rng.normal(size=len(self.names)), "f2": rng.normal(size=len(self.names))})

    def regime(self, T, h):
        return [0.7, 0.2, 0.1], "v"


def test_rehearsal_decide_mature_verdict(world, tmp_path, monkeypatch):
    from vanta import labels as L
    monkeypatch.setattr(fl, "COUNTED_WEEKS_NEEDED", 1)
    monkeypatch.setattr(fl, "HORIZONS", (H,))
    names = [*NAMES, "DELIST"]                      # FULL LOCKUP GAP HALT(for good) LOCKDOWN LATE(back after 3) DELIST
    monkeypatch.setattr(run_m1b, "build_candidates", lambda dates, cliff: pd.DataFrame(
        {"decision_date": dates[0], "symbol": names, "liquidity_rank": 10}))
    w = A.make_world(tmp_path / "w")
    log, clock = w["log"], w["clock"]
    world(ALL[P])                                   # bars through T

    def provider(last):
        world(last)
        write_symbol(config.ADJUSTED_PRICES_DIR, config.CIRCUIT_FEATURES_DIR, "DELIST", last)
        px = pd.read_parquet(config.ADJUSTED_PRICES_DIR / "DELIST.parquet")
        dead = px[px["DATE"] <= ALL[P + 8]]
        dead.to_parquet(config.ADJUSTED_PRICES_DIR / "DELIST.parquet", index=False)
        monkeypatch.setattr(L, "load_terminal_values", lambda *a, **k: {"DELIST": (ALL[P + 8], float(dead["ADJ_CLOSE"].iloc[-1]))}
                            if len(dead) == P + 9 else {})
        return Rehearsal(tmp_path / f"r{last.date()}{len(list(tmp_path.glob('r*')))}", last, names)

    block = fl.decide(T, log=log, provider=provider(T), models=w["store"], calibration=w["cal"])
    assert block["kind"] == "decision"
    cal = fl.Calibration(tmp_path / "cal2", clock=clock)
    cal.build(pd.DataFrame({"decision_date": T, "symbol": names, "horizon": H, "run": fl.RUNS[0], "b1": 1.0,
                            "regime_posterior": [[1.0, 0.0, 0.0]] * len(names), "hmm_version": "v"}), last_week=T)
    for day, waiting, written in [(ALL[P + H + 1], ["HALT", "LATE"], 1), (ALL[P + H + 4], ["HALT"], 1), (ALL[P + H + 20], ["HALT"], 0)]:
        clock.set(f"{day.date()} 20:00:00")
        p = provider(day)
        got, got_cal = fl.mature(log, p), fl.mature_calibration(cal, p)
        assert got["written"] == written and got_cal["written"] == written, (day, got, got_cal)
        assert [x["symbol"] for x in got["waiting"]] == waiting == sorted(x["symbol"] for x in got_cal["waiting"])
        assert log.matured_counted_weeks(H) == []
    files = {f: f.read_bytes() for f in (log.root).rglob("*") if f.is_file()}
    with pytest.raises(fl.Refused, match="open trade.*19 passed.*HALT"):          # 19 sessions after the verdict was due: still waiting
        fl.verdict_rows(log, provider(ALL[P + H + 20]), H)
    got = fl.verdict_rows(log, provider(ALL[P + H + 21]), H)
    assert got["unresolved"] == 1
    out = got["line1"].set_index("symbol")
    assert out["exit_kind"].dropna().to_dict() == {"FULL": "NORMAL", "LOCKDOWN": "NORMAL", "DELIST": "DELISTED",
                                                   "LATE": "FIRST_CLOSE_AFTER_HALT", "HALT": "UNRESOLVED_EXIT"}
    assert out.loc["LOCKUP", "fill_status"] == "NO_FILL_UPPER_LOCK" and out.loc["GAP", "fill_status"] == "NO_FILL_NO_TRADE"
    assert len(out) == 7 and out["y_net"].notna().sum() == 5
    assert got["line2"].set_index("symbol").loc["HALT", "y_net"] < -1.0
    assert {f: f.read_bytes() for f in (log.root).rglob("*") if f.is_file()} == files          # the closing rule writes nothing
    pooled = cal.frame().set_index("symbol")
    assert list(pooled.index[pooled["fill_status"] == "PENDING"]) == ["HALT"] and pooled["y_net"].notna().sum() == 4
    assert "Weeks with open trades: h20 1" in fl.interim(log)
    assert log.verify_chain() == [] and cal.verify() == []
    assert fl.recheck(log, provider(ALL[P + H + 21])) == {"corrections": 0, "same": 1}


def test_resolved_and_never_filled_rows_are_exactly_m4s_own_labels(world):
    """No label value and no fill_status differs from M4's builder plus its impact floor (vanta.labels and vanta.m2 are not changed)."""
    from scripts import run_m2, run_m3, run_m4
    provider = world(ALL[P + H + 4])
    got = provider.outcomes(T, H).set_index("symbol")
    cands = run_m1b.build_candidates(pd.DatetimeIndex([T]), run_m4.CLIFF)
    with run_m2._hold_labels():
        labels = run_m1b.build_labels(cands, H, run_m4.NO_LEVEL, run_m4.NO_LEVEL, provider.work / "direct", provider.sessions(), {})
    m4 = run_m3._apply_impact(cands.merge(labels, on=["symbol", "decision_date"]), "floor").set_index("symbol")
    m4 = m4.loc[got.index]
    assert got["fill_status"].tolist() == m4["fill_status"].tolist()
    done = got["unresolved"].isna()
    assert done.sum() == 5 and np.array_equal(got.loc[done, "y_net"].to_numpy(float), m4.loc[done, "y_net"].to_numpy(float), equal_nan=True)
    assert got.loc[done, "label_end_date"].equals(m4.loc[done, "label_end_date"])


def test_the_verdict_never_drops_a_stock_whose_value_cannot_be_read(world, tmp_path, monkeypatch):
    monkeypatch.setattr(fl, "COUNTED_WEEKS_NEEDED", 1)
    clock = A.Clock("2027-01-09 12:00:00")
    log = A.mklog(tmp_path, clock)
    add_week(log, NAMES)
    monkeypatch.setattr(fl, "HORIZONS", (H,))
    provider = world(ALL[P + H + 21])
    (config.ADJUSTED_PRICES_DIR / "HALT.parquet").unlink()
    with pytest.raises(fl.Refused, match="no value can be read for .*HALT"):
        fl.verdict_rows(log, provider, H)


# ---------------------------------------------------------------------------------------------------- review round (VERIFIER, TESTER)
def _judged(world, tmp_path, monkeypatch, names):
    monkeypatch.setattr(fl, "COUNTED_WEEKS_NEEDED", 1)
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    add_week(log, names)
    monkeypatch.setattr(fl, "HORIZONS", (H,))
    return log


def test_the_verdict_is_refused_while_adjusted_prices_lag_the_newest_session(world, tmp_path, monkeypatch):
    """A failed rebuild: a stock that traded again has no adjusted bar yet and must not become a total loss."""
    log = _judged(world, tmp_path, monkeypatch, ["FULL", "HALT"])
    provider = world(ALL[P + H + 21])
    for f in config.ADJUSTED_PRICES_DIR.glob("*.parquet"):
        df = pd.read_parquet(f)
        df[df["DATE"] <= ALL[P + H + 20]].to_parquet(f, index=False)
    with pytest.raises(fl.Refused, match="adjusted prices end on"):
        fl.verdict_rows(log, provider, H)


def test_recheck_lists_a_stock_that_vanished_from_the_data(world, tmp_path, monkeypatch):
    clock = A.Clock("2027-01-09 12:00:00")
    log = A.mklog(tmp_path, clock)
    add_week(log, ["FULL", "LOCKUP"])
    monkeypatch.setattr(fl, "HORIZONS", (H,))
    clock.set(f"{ALL[P + H + 1].date()} 20:00:00")
    assert fl.mature(log, world(ALL[P + H + 1]))["written"] == 1
    _without(monkeypatch, "LOCKUP")
    got = fl.recheck(log, world(ALL[P + H + 1]))
    assert got["vanished"] == [{"week": str(T.date()), "horizon": H, "symbols": ["LOCKUP"]}] and got["corrections"] == 0


def _calibrated(tmp_path, names=NAMES):
    clock = A.Clock("2027-01-09 12:00:00")
    cal = fl.Calibration(tmp_path / "cal", clock=clock)
    cal.root.mkdir()
    pd.DataFrame({"decision_date": T, "symbol": names, "horizon": H, "run": 1, "b1": 0.0}).to_parquet(cal.scores_path, index=False)
    cal.manifest_path.write_text(json.dumps({"hash": fl.sha256_file(cal.scores_path)}), encoding="utf-8")
    clock.set(f"{ALL[P + H + 1].date()} 20:00:00")
    return cal


def test_a_scored_stock_the_data_no_longer_gives_is_named(world, tmp_path):
    cal = _calibrated(tmp_path, [*NAMES, "GONE"])
    got = fl.mature_calibration(cal, world(ALL[P + H + 1]))
    assert "GONE" in [w["symbol"] for w in got["waiting"]]


def _killed_before_the_index_line(cal, provider, monkeypatch):
    def killed(line):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(fl, "_line_hash", killed)
        with pytest.raises(KeyboardInterrupt):
            fl.mature_calibration(cal, provider)


def test_a_kill_between_a_batch_file_and_its_index_line_is_recovered_and_the_orphan_kept(world, tmp_path, monkeypatch):
    cal, provider = _calibrated(tmp_path), world(ALL[P + H + 1])
    _killed_before_the_index_line(cal, provider, monkeypatch)
    left = (cal.root / "outcomes_0000.parquet").read_bytes()
    assert fl.mature_calibration(cal, provider)["written"] == 1 and cal.verify() == []
    assert [p.read_bytes() for p in cal.root.glob("*.orphan*")] == [left]


def test_anything_else_left_over_is_not_touched_and_says_what_to_do(world, tmp_path, monkeypatch):
    cal, provider = _calibrated(tmp_path), world(ALL[P + H + 1])
    _killed_before_the_index_line(cal, provider, monkeypatch)
    (cal.root / "outcomes_0003.parquet").write_bytes(b"x")
    with pytest.raises(fl.Refused, match="outcomes_0003.parquet.*not in the index"):
        fl.mature_calibration(cal, provider)
    assert sorted(p.name for p in cal.root.glob("outcomes_*")) == ["outcomes_0000.parquet", "outcomes_0003.parquet"]
    cal.index_path.write_text('{"file": "outc', encoding="utf-8")          # killed in the middle of the line itself
    with pytest.raises(fl.Refused, match="index.*line 1 cannot be read"):
        fl.mature_calibration(cal, provider)
