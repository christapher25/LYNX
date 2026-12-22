"""R27-FOLD: the fold stages on synthetic data with a tiny stand-in encoder (CPU). No real price, label or checkpoint is read."""
import dataclasses
import json

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from kg import edges as kg_edges  # noqa: E402
from prism import corpus, fold as F, head_features, head_train, lineage, windows  # noqa: E402

SESSIONS = [d.date() for d in pd.bdate_range("2008-01-01", "2017-12-29")]
SYMBOLS = [f"S{i:02d}" for i in range(15)]


class Encoder(torch.nn.Module):
    """(b, 250, 6) -> (b, 50, 256): a fixed linear map of the window's patches, so z depends on the window and nothing else."""
    def __init__(self):
        super().__init__()
        g = torch.Generator().manual_seed(7)
        self.register_buffer("w", torch.randn(30, 256, generator=g))

    def encode(self, x, mask):
        return x.reshape(len(x), 50, 30).float() @ self.w


def _series():
    out = {}
    for i, sym in enumerate(SYMBOLS):
        rng = np.random.default_rng(i)
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(SESSIONS))))
        out[sym] = corpus.build_series(SESSIONS, c, c * 1.01, c * 0.99, c, rng.integers(1000, 9000, len(c)), sym)
    return out


def _edge_table(pairs):
    return pd.DataFrame([{"src": a, "dst": b, "edge_type": "same_sector", "valid_from": pd.Timestamp(f), "valid_to": pd.Timestamp(t) if t else pd.NaT}
                         for a, b, f, t in pairs])


PAIRS = [("S00", "S01", "2008-01-01", None), ("S02", "S03", "2008-01-01", None)]


def _kg(tmp_path, pairs=PAIRS, through="2017-12-29", name="kg", **kw):
    kg_dir = tmp_path / name
    if not kg_dir.exists():
        kw = {"data_through": through, "code_commit": "abc", "history_fingerprint": "h", **kw}
        kg_edges.write_edges(_edge_table(pairs), "same_sector", kg_dir, "v1", **kw)
    return kg_dir


def _raw():
    out = {}
    for i, sym in enumerate(SYMBOLS):
        c = np.full(len(SESSIONS), 100.0 + i)
        out[sym] = pd.DataFrame({"DATE": pd.to_datetime(SESSIONS), "OPEN": c, "HIGH": c + 1, "LOW": c - 1, "CLOSE": c, "VOLUME": c * 10})
    return out


def _inputs(tmp_path, h=20):
    rng = np.random.default_rng(3)
    year_ends = [next(i for i, d in enumerate(SESSIONS) if d.year == y) - 3 for y in range(2011, 2017)]     # labels that cross a year
    days = sorted(set(range(520, len(SESSIONS) - 70, 63)) | set(year_ends))
    rows, traded = [], {}
    for i in days:
        d = SESSIONS[i]
        traded[d] = set(SYMBOLS)
        for s in SYMBOLS:
            rows.append({"decision_date": d, "symbol": s, "label_end_date": SESSIONS[i + h], "y_net": rng.normal(0, 0.05),
                         "atr_pct_20": 0.02 + rng.random() / 100, "atr_normalized": rng.random(), "f1": rng.normal(),
                         "liquidity_rank": 1 + SYMBOLS.index(s)})
    return F.FoldInputs(SESSIONS, pd.DataFrame(rows), ["atr_normalized", "f1"], _series(),
                        pd.DataFrame({"symbol": ["S00"], "ex_date": [pd.Timestamp("2011-03-01")], "adjustment_factor": [0.5]}), _raw(),
                        traded, _kg(tmp_path), "v1")


def _manifest(tmp_path, year):
    folder = tmp_path / f"encoder{year}"
    folder.mkdir(exist_ok=True)
    w = folder / "enc.pt"
    w.write_bytes(b"weights %d" % year)
    cutoff = windows.cutoff_for(year, SESSIONS)
    return lineage.write_manifest(weights_path=w, fold=year, cutoff=cutoff, parent_manifest=None, input_files=[], eligible_count=1,
                                  max_window_end=cutoff - pd.Timedelta(days=7).to_pytimedelta(), code_commit="x", config_hash="y", seed=0)


def _spec(tmp_path, year=2015, **kw):
    return F.Spec(**{"year": year, "horizon": 20, "run": 0, "relations": ("same_sector",), "corr_knn_direction": None,
                     "encoder_manifest": _manifest(tmp_path, year), "epochs": 1,
                     "atr_definition": "wilder20", "empty_inputs": "missing", **kw})


def _val(folder):
    return pd.read_parquet(folder / "val_scores.parquet")


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("base")
    inp = _inputs(tmp)
    folder = F.train_val(inp, _spec(tmp), Encoder(), tmp / "out")
    return tmp, inp, folder


def test_train_val_writes_a_head_and_scores_only_the_validation_year(base):
    tmp, inp, folder = base
    s = _val(folder)
    assert {d.year for d in s["decision_date"]} == {2014} and np.isfinite(s["score"]).all()
    assert (folder / "head.pt").is_file() and not (folder / "test_scores.parquet").exists()
    lineage.verify_chain(folder / "head.pt.manifest.json", pd.Timestamp("2015-01-01").date(), SESSIONS)
    # a label that ends in the test year is test data: blank, never read
    ends = inp.rows.set_index(["decision_date", "symbol"])["label_end_date"]
    late = [ends[(d, sym)] >= pd.Timestamp("2015-01-01").date() for d, sym in zip(s["decision_date"], s["symbol"])]
    assert any(late) and s["y_net"][late].isna().all() and s["y_net"][~np.array(late)].notna().all()


def test_nothing_dated_in_or_after_the_test_year_changes_train_val(base, tmp_path):
    tmp, inp, folder = base
    other = _inputs(tmp_path)
    later = pd.to_datetime(other.rows["decision_date"]) >= "2015-01-01"
    other.rows.loc[later, ["y_net", "atr_pct_20", "f1"]] = 99.0
    for s in other.series.values():
        s.values[s.dates >= np.datetime64("2015-01-01"), :4] *= -3
    other.kg_dir = _kg(tmp_path, PAIRS + [("S04", "S05", "2015-01-01", None)], name="kg_later")
    other.actions.loc[len(other.actions)] = ["S01", pd.Timestamp("2016-05-02"), 0.1]
    for f in other.raw.values():
        f.loc[f["DATE"] >= "2015-01-01", "CLOSE"] *= 3
    again = F.train_val(other, _spec(tmp_path), Encoder(), tmp_path / "out")
    pd.testing.assert_frame_equal(_val(again), _val(folder))
    rec = json.loads((folder / "run_record.json").read_text())
    assert rec["validation_labels_blanked"] == int(_val(folder)["y_net"].isna().sum()) > 0
    assert json.loads((again / "run_record.json").read_text())["history_fingerprint"] == \
        json.loads((folder / "run_record.json").read_text())["history_fingerprint"]


def test_a_resumed_run_equals_an_uninterrupted_one_and_fits_only_what_is_missing(base, tmp_path, monkeypatch):
    tmp, inp, folder = base
    spec, out, real, seen = _spec(tmp_path), tmp_path / "out", head_train.train_model, []

    def stop_at_third(dates, relations, seed, **kw):
        if seed == 2:
            raise KeyboardInterrupt
        return real(dates, relations, seed, **kw)

    monkeypatch.setattr(F.head_train, "train_model", stop_at_third)
    with pytest.raises(KeyboardInterrupt):
        F.train_val(inp, spec, Encoder(), out)
    assert not F.run_dir(out, 2015, 20, 0).exists()
    with pytest.raises(F.FoldRefusal, match="other inputs"):
        F.train_val(inp, dataclasses.replace(spec, epochs=2), Encoder(), out)
    monkeypatch.setattr(F.head_train, "train_model", lambda d, r, seed, **kw: seen.append(seed) or real(d, r, seed, **kw))
    done = F.train_val(inp, spec, Encoder(), out)
    assert seen == [2, 3, 4]
    pd.testing.assert_frame_equal(_val(done), _val(folder))
    with pytest.raises(F.FoldRefusal, match="never overwritten"):
        F.train_val(inp, spec, Encoder(), out)


def test_a_wrong_encoder_a_missing_direction_and_empty_dates_refuse(base, tmp_path):
    _, inp, _ = base
    out = tmp_path / "out"
    with pytest.raises(F.FoldRefusal, match="fold 2016"):
        F.train_val(inp, _spec(tmp_path, encoder_manifest=_manifest(tmp_path, 2016)), Encoder(), out)
    with pytest.raises(F.FoldRefusal, match="D-10"):
        F.train_val(inp, _spec(tmp_path, relations=("corr_knn",)), Encoder(), out)
    day = sorted(inp.traded)[3]
    lost = dataclasses.replace(inp, traded={**inp.traded, day: set()})
    with pytest.raises(F.FoldRefusal, match="lose every candidate"):
        F.run_coverage(lost, _spec(tmp_path), Encoder(), out)
    with pytest.raises(F.FoldRefusal, match="empty list"):
        F.run_coverage(dataclasses.replace(inp, rows=inp.rows.iloc[:0]), _spec(tmp_path), Encoder(), out)
    assert not list(out.rglob("*.parquet"))


def test_coverage_reads_no_label(base, tmp_path):
    _, inp, _ = base
    blind = dataclasses.replace(inp, rows=inp.rows.drop(columns=["y_net", "label_end_date", "atr_pct_20", "f1"]))
    table = F.run_coverage(blind, _spec(tmp_path), Encoder(), tmp_path / "out")
    assert (table["kept"] == len(SYMBOLS)).all() and (table["share_lost"] == 0).all()


def test_the_test_year_is_scored_only_behind_an_unchanged_continue_decision(base, tmp_path, monkeypatch):
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    out, load = tmp_path / "out", lambda h, end: inp
    specs = {y: _spec(tmp_path, y) for y in (2015, 2016)}
    F.train_val(inp, specs[2015], Encoder(), out)
    with pytest.raises(F.FoldRefusal, match="decide"):
        F.test_year(inp, specs[2015], Encoder(), out)
    with pytest.raises(F.FoldRefusal, match="missing input"):
        F.decide(load, out, years=(2015, 2016), horizons=(20,))
    F.train_val(inp, specs[2016], Encoder(), out)
    doc = F.decide(load, out, years=(2015, 2016), horizons=(20,))
    ic = [F.wf.rank_ic_by_date(_val(F.run_dir(out, y, 20, 0))).dropna().mean() for y in (2015, 2016)]
    assert doc["mean_validation_rank_ic"]["20"] == pytest.approx(np.mean(ic))
    assert doc["decision"] == ("continue" if np.mean(ic) > 0 else "stop") and len(doc["inputs"]) == 4
    path = out / "decision.json"
    path.write_text(json.dumps({**doc, "decision": "stop"}))
    with pytest.raises(F.FoldRefusal, match="no test year"):
        F.test_year(inp, specs[2015], Encoder(), out)
    path.write_text(json.dumps({**doc, "decision": "continue"}))
    moved = dataclasses.replace(inp, actions=inp.actions.assign(adjustment_factor=0.25))
    with pytest.raises(F.FoldRefusal, match="history_fingerprint"):
        F.test_year(moved, specs[2015], Encoder(), out)
    scored = pd.read_parquet(F.test_year(inp, specs[2015], Encoder(), out))
    assert {d.year for d in scored["decision_date"]} == {2015} and list(scored.columns) == ["decision_date", "symbol", "score"]
    with pytest.raises(F.FoldRefusal, match="once"):
        F.test_year(inp, specs[2015], Encoder(), out)
    val = F.run_dir(out, 2016, 20, 0) / "val_scores.parquet"
    val.write_bytes(val.read_bytes() + b" ")
    with pytest.raises(F.FoldRefusal, match="missing or changed"):
        F.test_year(inp, specs[2016], Encoder(), out)


def test_a_negative_validation_ic_stops(base, tmp_path, monkeypatch):
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([-0.1, 0.0]))
    out = tmp_path / "out"
    F.train_val(inp, _spec(tmp_path), Encoder(), out)
    assert F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,))["decision"] == "stop"


def test_an_edge_is_used_only_while_it_is_valid_and_traded(tmp_path):
    inp = _inputs(tmp_path)
    inp.kg_dir = _kg(tmp_path, [("S00", "S01", "2012-03-01", "2012-06-01"), ("S02", "S03", "2012-07-01", None)], name="dated")
    days = [pd.Timestamp(d).date() for d in ("2012-02-29", "2012-03-01", "2012-05-31", "2012-06-01")]
    traded = {d: set(SYMBOLS) for d in days}
    traded[days[2]] = {"S00", "S02", "S03"}
    edges, _, _ = F.stage_edges(inp, ("same_sector",), days, traded)
    assert [edges[d]["same_sector"] for d in days] == [[], [("S00", "S01")], [], []]


@pytest.mark.parametrize("fault, match", [("no_sidecar", "sidecar"), ("changed", "differs"), ("short", "is needed")])
def test_an_edge_file_without_proof_or_too_short_is_refused(tmp_path, fault, match):
    inp = _inputs(tmp_path)
    if fault == "no_sidecar":
        kg_edges.write_edges(_edge_table(PAIRS), "same_sector", tmp_path / "bad", "v1")
        inp.kg_dir = tmp_path / "bad"
    elif fault == "short":
        inp.kg_dir = _kg(tmp_path, through="2012-01-31", name="bad")
    else:
        inp.kg_dir = _kg(tmp_path, name="bad")
        _edge_table(PAIRS[:1]).to_parquet(inp.kg_dir / "edges" / "same_sector__v1.parquet", index=False)
    days = [pd.Timestamp("2012-05-31").date()]
    with pytest.raises(F.FoldRefusal, match=match):
        F.stage_edges(inp, ("same_sector",), days, {days[0]: set(SYMBOLS)})
    with pytest.raises(ValueError, match="together"):
        kg_edges.write_edges(_edge_table(PAIRS), "same_sector", tmp_path / "half", "v1", data_through="2012-01-31")


def test_on_a_rebuild_day_only_the_new_months_correlation_edges_count(tmp_path):
    """The builder's own output: valid [month start, next month start). valid_to is exclusive, so the two months never count together."""
    days = [d for d in SESSIONS if pd.Timestamp("2011-07-01").date() <= d <= pd.Timestamp("2012-04-30").date()]
    rng = np.random.default_rng(5)
    r = rng.normal(0, 0.01, (len(days), 3))
    r[:, 1] += r[:, 0]
    r[-45:, 2] += 3 * r[-45:, 0]                                       # the pair changes late, so the months' edges differ
    built = kg_edges.corr_knn_edges(pd.DataFrame(r, index=days, columns=["S00", "S01", "S02"]), days,
                                    {2011: {"S00", "S01", "S02"}, 2012: {"S00", "S01", "S02"}}, k=1, window=60, min_valid=50)
    inp = _inputs(tmp_path)
    inp.kg_dir = tmp_path / "knn"
    history = kg_edges.history_fingerprint(inp.raw, inp.actions, pd.Timestamp(days[-1]) + pd.Timedelta(days=1))
    kg_edges.write_edges(built, "corr_knn", inp.kg_dir, "v1", data_through=days[-1], code_commit="abc", history_fingerprint=history)
    starts = [d for d in kg_edges.month_starts(days) if pd.Timestamp(d) in set(built["valid_from"])]
    old_start, new_start = starts[-2], starts[-1]
    before = days[days.index(new_start) - 1]
    asked = [before, new_start]
    edges, _, _ = F.stage_edges(inp, ("corr_knn",), asked, {d: set(SYMBOLS) for d in asked})
    for day, month in ((before, old_start), (new_start, new_start)):
        want = built[built["valid_from"] == pd.Timestamp(month)]
        assert sorted(edges[day]["corr_knn"]) == sorted(zip(want["src"], want["dst"])) and len(want) == 3


# ---- the test stage and the command (scripts/prism_fold.py) -----------------------------------------------------------------------------------
def test_later_prices_and_rows_change_no_test_score(base, tmp_path, monkeypatch):
    """Scores up to a day of the test year are the same when everything after that day is different."""
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    got = {}
    for name in ("plain", "other"):
        data = _inputs(tmp_path / name) if name == "other" else inp
        out, spec = tmp_path / name / "out", _spec(tmp_path)
        F.train_val(inp, spec, Encoder(), out)
        F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,))
        in_test = sorted(d for d in data.traded if d.year == 2015)
        cut = in_test[1]
        if name == "other":
            for s in data.series.values():
                s.values[s.dates > np.datetime64(cut), :4] *= -3
            data.rows.loc[data.rows["decision_date"] > cut, ["f1", "atr_pct_20", "y_net"]] = 99.0
        s = pd.read_parquet(F.test_year(data, spec, Encoder(), out))
        got[name] = s[s["decision_date"] <= cut].reset_index(drop=True)
    assert len(got["plain"]) and got["plain"]["decision_date"].nunique() == 2
    pd.testing.assert_frame_equal(got["plain"], got["other"])


STARTS = {"delivery": 2019, "circuits": 2020, "pledging": 2022}     # the real first years on B1's stored panel


def _block(name):
    from scripts import m4_inputs
    got = [c for c in m4_inputs.BLOCK_SPECS[name].value_columns if c in m4_inputs.M4_FEATURES]
    return [c for c in got if not c.startswith("hit_")]        # the circuit hits come from prices and have values from the start


class _B1:
    """Stands in for scripts/run_m4.py: B1's real column names, the real run_m3._apply_impact, and a record of what it was asked for."""
    def __init__(self, rows):
        from scripts import run_m3
        self.run_m3, self.asked, self.label_free = run_m3, [], False
        self.rows = rows.assign(decision_date=pd.to_datetime(rows["decision_date"]))

    def _sessions(self):
        return pd.DatetimeIndex(SESSIONS)

    def routed(self, mechanics):
        import contextlib
        return contextlib.nullcontext()

    def _candidates(self, sessions):
        # B1's candidates run on to the data end, well past any one fold: that is why the panel over all of them holds the late blocks
        late = [pd.Timestamp(f"{y}-06-03") for y in range(2018, 2024)]
        more = pd.DataFrame([{"decision_date": d, "symbol": s, "liquidity_rank": 1} for d in late for s in SYMBOLS])
        return pd.concat([self.rows[["decision_date", "symbol", "liquidity_rank"]], more], ignore_index=True)

    def _labels(self, cands, h, sessions):
        assert not self.label_free, "the labeller ran in a stage that needs no label"
        self.asked.append(("labels", cands["decision_date"].max()))
        out = cands.merge(self.rows[["decision_date", "symbol", "label_end_date", "y_net"]], on=["decision_date", "symbol"])
        return out.assign(fill_status="FILLED", cost_impact=0.0)

    def _features(self, df, sessions):
        from scripts import m4_inputs
        self.asked.append(("features", df["decision_date"].max()))
        values = {c: np.arange(len(df), dtype=float) for c in m4_inputs.M4_FEATURES}
        panel = df[["decision_date", "symbol"]].assign(**values)
        for block, year in STARTS.items():
            panel.loc[panel["decision_date"] < f"{year}-01-01", _block(block)] = np.nan
        m4_inputs.check_inputs(panel)                                                                # B1's own refusal
        return panel, list(m4_inputs.M4_FEATURES)


def _bars(symbol):
    """High-low range of 2 around a flat 100: ATR% is 0.02 exactly."""
    flat = np.full(len(SESSIONS), 100.0)
    return pd.DataFrame({"DATE": pd.to_datetime(SESSIONS), "ADJ_HIGH": flat + 1, "ADJ_LOW": flat - 1, "ADJ_CLOSE": flat})


def test_the_loader_takes_b1s_rows_with_b1s_impact_floor_and_asks_no_label_from_the_test_year(tmp_path):
    from scripts import m4_inputs, prism_fold as P
    from vanta import m1
    inp = _inputs(tmp_path)
    b1 = _B1(inp.rows)
    sessions, rows, cols = P.b1_rows(20, pd.Timestamp("2015-01-01"), b1, bars=_bars)
    assert cols == list(m4_inputs.M4_FEATURES) and "atr_pct_20" not in cols and "atr_normalized" in cols
    asked = dict(b1.asked)
    assert sessions == SESSIONS and asked["labels"] < pd.Timestamp("2015-01-01") < asked["features"]     # labels cut; the panel is B1's
    assert rows["decision_date"].max() < pd.Timestamp("2015-01-01")
    late = [c for b in STARTS for c in _block(b)]
    assert len(late) == 11 and rows[late].isna().all().all()                          # as folds 2016-2020 really are
    want = b1.rows[b1.rows["decision_date"] < "2015-01-01"].reset_index(drop=True)
    floor = want["liquidity_rank"].map(m1.impact_floor_per_side) * 2
    np.testing.assert_allclose(rows["y_net"].to_numpy(), (want["y_net"] - floor).to_numpy())
    assert (rows["y_net"].to_numpy() < want["y_net"].to_numpy()).all()
    np.testing.assert_allclose(rows["atr_pct_20"], 0.02)


def test_atr_pct_20_reads_nothing_after_the_day_and_needs_20_sessions(tmp_path):
    rng = np.random.default_rng(2)
    close = 100 + rng.normal(0, 1, 60).cumsum()
    days = pd.bdate_range("2020-01-01", periods=60)
    f = pd.DataFrame({"DATE": days, "ADJ_HIGH": close + 2, "ADJ_LOW": close - 1, "ADJ_CLOSE": close})
    rows = pd.DataFrame({"decision_date": [days[10], days[19], days[39], pd.Timestamp("2021-06-01")], "symbol": "A"})
    got = head_features.atr_pct_20(rows, lambda s: f)
    later = f.copy()
    later.loc[40:, ["ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE"]] *= 7
    assert np.isnan(got[[0, 3]]).all() and np.isfinite(got[[1, 2]]).all()
    np.testing.assert_array_equal(got, head_features.atr_pct_20(rows, lambda s: later))
    scaled = f.assign(**{c: f[c] * 0.5 for c in ("ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE")})           # a later split changes no ratio
    np.testing.assert_allclose(got, head_features.atr_pct_20(rows, lambda s: scaled))
    tr = pd.concat([f.ADJ_HIGH - f.ADJ_LOW, (f.ADJ_HIGH - f.ADJ_CLOSE.shift()).abs(), (f.ADJ_LOW - f.ADJ_CLOSE.shift()).abs()], axis=1).max(axis=1)
    wilder = tr.iloc[0]
    for v in tr.iloc[1:20]:
        wilder += (v - wilder) / 20
    assert got[1] == pytest.approx(wilder / close[19])


def test_the_loader_runs_no_labeller_for_coverage_and_test(tmp_path):
    from scripts import prism_fold as P
    inp = _inputs(tmp_path)
    b1 = _B1(inp.rows)
    b1.label_free = True
    _, rows, cols = P.b1_rows(20, pd.Timestamp("2016-01-01"), b1, labels=False, bars=_bars)
    assert list(rows.columns) == ["decision_date", "symbol", *cols] and [kind for kind, _ in b1.asked] == ["features"]


def test_the_history_is_read_from_the_adjusted_files_and_the_actions(tmp_path):
    from scripts import prism_fold as P
    adj, act = tmp_path / "adj", tmp_path / "act"
    adj.mkdir(), act.mkdir()
    days = pd.bdate_range("2020-01-01", periods=5)
    cols = list(corpus.NSE_COLUMNS)
    raw_cols = {c: [1.0, 2, 3, 4, 5] for c in kg_edges.RAW_COLUMNS[1:]}
    frame = pd.DataFrame({cols[0]: days, **{c: [10.0, 11, 12, np.nan, 14] for c in cols[1:5]}, cols[5]: [1, 2, 3, 4, 5], **raw_cols})
    frame.to_parquet(adj / "AAA.parquet", index=False)
    pd.DataFrame({"ex_date": [days[2]], "adjustment_factor": [0.5], "raw_subject": ["x"]}).to_parquet(act / "AAA.parquet", index=False)
    series, actions, close, raw = P.read_history(adj, act)
    assert list(raw["AAA"].columns) == list(kg_edges.RAW_COLUMNS)
    assert list(series) == ["AAA"] and actions[["symbol", "adjustment_factor"]].values.tolist() == [["AAA", 0.5]]
    assert kg_edges.traded_on(close, days[1]) == {"AAA"} and kg_edges.traded_on(close, days[3]) == set()


def test_the_command_refuses_without_lead_direction_clean_tree_or_arguments(tmp_path, capsys):
    from scripts import prism_fold as P
    calls = []
    deps = dict(check_gates=lambda **k: calls.append("gates"), commit=lambda: "abc", tree=dict,
                loader=lambda *a, **k: calls.append("load"), encoder=lambda *a: calls.append("encoder"))
    base_args = ["train-val", "--fold", "2016", "--horizon", "20", "--run", "0", "--encoder-manifest", "m.json", "--kg-version", "v1",
                 "--device", "cpu", "--out-root", str(tmp_path)]
    assert P.main(base_args, **deps) == 2 and "LEAD" in capsys.readouterr().err
    assert P.main(base_args + ["--i-am-lead"], **deps) == 2 and "D-10" in capsys.readouterr().err
    assert P.main(base_args + ["--i-am-lead", "--corr-direction", "source_to_target"], **deps) == 2 and "D-13" in capsys.readouterr().err
    two = ["--i-am-lead", "--corr-direction", "source_to_target", "--atr-definition", "wilder20"]
    assert P.main(base_args + two, **deps) == 2 and "D-14" in capsys.readouterr().err
    assert "load" not in calls
    assert P.main(["train-val", "--i-am-lead"], **deps) == 2 and "--fold" in capsys.readouterr().err

    def dirty():
        raise F.FoldRefusal("the working tree has changes")

    decided = ["--i-am-lead", "--corr-direction", "source_to_target", "--atr-definition", "wilder20", "--empty-inputs", "missing"]
    assert P.main(base_args + decided, **{**deps, "commit": dirty}) == 2
    assert "working tree" in capsys.readouterr().err and "load" not in calls
    assert P.main(["decide", "--i-am-lead", "--out-root", str(tmp_path)], **{**deps, "commit": dirty}) == 2
    assert "working tree" in capsys.readouterr().err and not (tmp_path / "decision.json").exists() and "load" not in calls

    class Out:
        def __init__(self, stdout):
            self.stdout = stdout

    with pytest.raises(F.FoldRefusal):
        P.commit_of_clean_tree(run=lambda *a, **k: Out(" M x.py"))
    assert P.commit_of_clean_tree(run=lambda cmd, **k: Out("" if "status" in cmd else "abc123\n")) == "abc123"


def test_the_command_runs_coverage_train_val_and_passes_the_stage_its_end(tmp_path, base):
    from scripts import prism_fold as P
    _, inp, folder = base
    ends, manifest = [], _manifest(tmp_path, 2015)

    def loader(kg_dir, version, **kw):
        return lambda h, end: ends.append(end) or inp

    decided = ["--atr-definition", "wilder20", "--empty-inputs", "missing"]
    args = ["--fold", "2015", "--horizon", "20", "--run", "0", "--encoder-manifest", str(manifest), "--kg-version", "v1", "--edge-types",
            "same_sector", "--device", "cpu", "--out-root", str(tmp_path / "out"), "--i-am-lead"]
    deps = dict(check_gates=lambda **k: None, commit=lambda: "abc", tree=dict, loader=loader, encoder=lambda *a: Encoder())
    assert P.main(["coverage", *args], **deps) == 0 and (tmp_path / "out" / "fold2015" / "h20" / "coverage.csv").is_file()     # no D-13, no D-14
    assert ends == [pd.Timestamp("2015-01-01")]


def test_decide_refuses_runs_trained_on_another_history(base, tmp_path, monkeypatch):
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    out = tmp_path / "out"
    F.train_val(inp, _spec(tmp_path), Encoder(), out)
    moved = dataclasses.replace(inp, actions=inp.actions.assign(adjustment_factor=0.25))
    with pytest.raises(F.FoldRefusal, match="history"):
        F.decide(lambda h, end: moved, out, years=(2015,), horizons=(20,))
    assert not (out / "decision.json").exists()


def test_a_name_with_no_price_bar_does_not_enter_the_training_constants(tmp_path):
    """Its features and label may be anything: the imputer, the winsor bounds and the scores stay the same."""
    got = []
    for name, wild in (("a", 0.0), ("b", 1e6)):
        inp = _inputs(tmp_path / name)
        train_days = [d for d in inp.traded if d.year < 2014]
        for d in train_days:
            inp.traded[d] = set(SYMBOLS) - {"S00", "S01"}
        out = (inp.rows["symbol"].isin(["S00", "S01"])) & inp.rows["decision_date"].isin(train_days)
        inp.rows.loc[out, ["y_net", "f1"]] = wild
        folder = F.train_val(inp, _spec(tmp_path), Encoder(), tmp_path / name / "out")
        got.append((json.loads((folder / "head.pt.prep.json").read_text()), _val(folder)["score"].to_numpy()))
    assert got[0][0] == got[1][0]
    np.testing.assert_array_equal(got[0][1], got[1][1])


def test_the_history_hash_ignores_a_later_split_and_sees_any_change_before_the_end():
    raw, end = _raw(), pd.Timestamp("2015-01-01")
    actions = pd.DataFrame({"symbol": ["S00"], "ex_date": [pd.Timestamp("2011-03-01")], "adjustment_factor": [0.5]})
    base = kg_edges.history_fingerprint(raw, actions, end)
    later = pd.concat([actions, pd.DataFrame({"symbol": ["S01"], "ex_date": [pd.Timestamp("2016-05-02")], "adjustment_factor": [0.1]})])
    assert kg_edges.history_fingerprint({**raw, "NEW": raw["S00"][raw["S00"]["DATE"] >= "2015-06-01"]}, later, end) == base
    price = {**raw, "S02": raw["S02"].assign(CLOSE=raw["S02"]["CLOSE"].where(raw["S02"].index != 10, 1.0))}
    assert kg_edges.history_fingerprint(price, actions, end) != base
    assert kg_edges.history_fingerprint(raw, actions.assign(adjustment_factor=0.25), end) != base
    added = pd.concat([actions, pd.DataFrame({"symbol": ["S01"], "ex_date": [pd.Timestamp("2014-05-02")], "adjustment_factor": [np.nan]})])
    assert kg_edges.history_fingerprint(raw, added, end) != base


def test_correlation_edges_from_another_history_and_empty_edge_files_are_refused(tmp_path):
    inp = _inputs(tmp_path)
    day = pd.Timestamp("2012-05-31").date()
    traded = {day: set(SYMBOLS)}
    good = kg_edges.history_fingerprint(inp.raw, inp.actions, pd.Timestamp("2018-01-01"))
    for name, history, table in (("good", good, _edge_table(PAIRS)), ("stale", "0" * 64, _edge_table(PAIRS)), ("empty", good, kg_edges._empty())):
        inp.kg_dir = tmp_path / name
        for rel in ("corr_knn", "same_sector"):
            kg_edges.write_edges(table, rel, inp.kg_dir, "v1", data_through="2017-12-31", code_commit="abc", history_fingerprint=history)
    inp.kg_dir = tmp_path / "good"
    assert F.stage_edges(inp, ("corr_knn", "same_sector"), [day], traded)[0][day]["corr_knn"]
    inp.kg_dir = tmp_path / "stale"
    with pytest.raises(F.FoldRefusal, match="another price or corporate-action history"):
        F.stage_edges(inp, ("corr_knn",), [day], traded)
    assert F.stage_edges(inp, ("same_sector",), [day], traded)[0][day]["same_sector"]          # recorded only: it does not depend on prices
    inp.kg_dir = tmp_path / "empty"
    with pytest.raises(F.FoldRefusal, match="leave the type out with --edge-types"):
        F.stage_edges(inp, ("same_sector",), [day], traded)


def test_decide_refuses_runs_of_one_fold_with_two_encoders_or_two_edge_versions(base, tmp_path, monkeypatch):
    _, inp, folder = base
    monkeypatch.setattr(F.head_train, "RUNS", 2)
    for field, value, match in (("encoder_manifest_sha256", "0" * 64, "one encoder"), ("kg_version", "v2", "one set of settings")):
        out = tmp_path / field
        for r in range(2):
            target = F.run_dir(out, 2015, 20, r)
            target.mkdir(parents=True)
            (target / "val_scores.parquet").write_bytes((folder / "val_scores.parquet").read_bytes())
            rec = json.loads((folder / "run_record.json").read_text())
            rec["run"] = r
            if r:
                rec[field] = value
            (target / "run_record.json").write_text(json.dumps(rec))
            (target / "head.pt").write_bytes(b"weights %d" % r)
        with pytest.raises(F.FoldRefusal, match=match):
            F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,))


def test_a_resume_on_changed_labels_is_refused(base, tmp_path, monkeypatch):
    _, inp, _ = base
    spec, out, real = _spec(tmp_path), tmp_path / "out", head_train.train_model

    def stop(dates, relations, seed, **kw):
        if seed == 1:
            raise KeyboardInterrupt
        return real(dates, relations, seed, **kw)

    monkeypatch.setattr(F.head_train, "train_model", stop)
    with pytest.raises(KeyboardInterrupt):
        F.train_val(inp, spec, Encoder(), out)
    monkeypatch.setattr(F.head_train, "train_model", real)
    changed = dataclasses.replace(inp, rows=inp.rows.assign(y_net=inp.rows["y_net"] * -1))
    with pytest.raises(F.FoldRefusal, match="other inputs"):
        F.train_val(changed, spec, Encoder(), out)


def test_a_copy_of_one_run_is_not_a_second_run(base, tmp_path, monkeypatch):
    _, inp, folder = base
    monkeypatch.setattr(F.head_train, "RUNS", 2)
    for r in range(2):
        target = F.run_dir(tmp_path, 2015, 20, r)
        target.mkdir(parents=True)
        for name in ("val_scores.parquet", "run_record.json", "head.pt"):
            (target / name).write_bytes((folder / name).read_bytes())
    with pytest.raises(F.FoldRefusal, match="holds the run of year 2015, h=20, run 0"):
        F.decide(lambda h, end: inp, tmp_path, years=(2015,), horizons=(20,))


def test_what_the_edge_builder_writes_the_driver_accepts(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    import config
    import data.trading_calendar as cal
    spec = importlib.util.spec_from_file_location("kg_build_edges_r27", Path(__file__).resolve().parents[1] / "scripts" / "kg_build_edges.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    days = [d.date() for d in pd.bdate_range("2023-01-02", "2023-09-29")]
    ann, uni, adj, act = (tmp_path / n for n in ("ann", "uni", "adj", "act"))
    for d in (ann, uni, adj, act):
        d.mkdir()
    pd.DataFrame({"PUBLISHED_AT": [pd.Timestamp("2023-09-29 10:00", tz="Asia/Kolkata")], "TICKER": ["A"], "INDUSTRY": ["Banks"]}
                 ).to_parquet(ann / "a.parquet", index=False)
    pd.DataFrame({"SYMBOL": ["A", "B", "C"]}).to_parquet(uni / "2023.parquet", index=False)
    rng = np.random.default_rng(0)
    for s in "ABC":
        close = 100 * np.exp(rng.normal(0, 0.01, len(days)).cumsum())
        pd.DataFrame({"DATE": pd.to_datetime(days), "ADJ_CLOSE": close, **{c: close for c in kg_edges.RAW_COLUMNS[1:]}}
                     ).to_parquet(adj / f"{s}.parquet", index=False)
    for name, value in (("ANNOUNCEMENTS_DIR", ann), ("UNIVERSE_DIR", uni), ("ADJUSTED_PRICES_DIR", adj), ("CORPORATE_ACTIONS_DIR", act)):
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(cal, "trading_sessions", lambda *a, **k: days)
    monkeypatch.setattr(cli, "_commit", lambda: "test")
    entities = tmp_path / "entities.parquet"
    from kg import entities as K
    K.build_entities([("INE000A01001", "A", "2023-01-02", "2023-09-29")]).to_parquet(entities, index=False)
    out = tmp_path / "out"
    assert cli.main(["--types", "corr_knn", "same_sector", "--start", "2023-08-01", "--out-dir", str(out), "--entities", str(entities)]) == 0
    version = next((out / "edges").glob("corr_knn__*.parquet")).stem.split("__")[1]
    for rel in ("corr_knn", "same_sector"):
        table, _, side = kg_edges.read_edges_checked(out, rel, version, days[-1])
        assert side["code_commit"] == "test"
    history = kg_edges.history_fingerprint(kg_edges.read_raw(adj), kg_edges.read_actions(act), pd.Timestamp(days[-1]) + pd.Timedelta(days=1))
    assert kg_edges.read_edges_checked(out, "corr_knn", version, days[-1])[2]["history_fingerprint"] == history



def test_a_changed_module_blocks_and_an_unrelated_file_does_not(base, tmp_path, monkeypatch):
    from scripts import run_baselines  # noqa: F401  (imported, so recorded)
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 2)
    out, real = tmp_path / "out", head_train.train_model
    tree = {p: "1" for p in [*F.imported_paths(), "kg/sector_map.csv", "docs/readme.md", "web/app.ts"]}
    first = _spec(tmp_path, code_commit="a" * 40, tree=lambda: dict(tree))

    def stop(dates, relations, seed, **kw):
        if seed == 1:
            raise KeyboardInterrupt
        return real(dates, relations, seed, **kw)

    monkeypatch.setattr(F.head_train, "train_model", stop)
    with pytest.raises(KeyboardInterrupt):
        F.train_val(inp, first, Encoder(), out)
    monkeypatch.setattr(F.head_train, "train_model", real)
    with pytest.raises(F.FoldRefusal, match="code changed"):
        F.train_val(inp, dataclasses.replace(first, tree=lambda: {**tree, "prism/fold.py": "2"}), Encoder(), out)
    later = dataclasses.replace(first, code_commit="b" * 40, tree=lambda: {**tree, "docs/readme.md": "2", "jobs.json": "9"})
    F.train_val(inp, later, Encoder(), out)                                   # an unrelated commit in between
    F.train_val(inp, dataclasses.replace(later, run=1), Encoder(), out)
    rec = json.loads((F.run_dir(out, 2015, 20, 0) / "run_record.json").read_text())
    assert rec["code_commit"] == "b" * 40 and {"scripts/run_baselines.py", "prism/fold.py", "kg/sector_map.csv"} <= set(rec["code"]["files"])
    assert "docs/readme.md" not in rec["code"]["files"] and set(rec["code"]["versions"]) == {"torch", "numpy", "pandas"}
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    for path in ("scripts/run_baselines.py", "kg/sector_map.csv"):
        with pytest.raises(F.FoldRefusal, match="code changed"):
            F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,), tree=lambda: {**tree, path: "2"})
    monkeypatch.setattr(F, "versions", lambda: {"torch": "other", "numpy": np.__version__, "pandas": pd.__version__})
    with pytest.raises(F.FoldRefusal, match="torch"):
        F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,), tree=lambda: dict(tree))
    monkeypatch.undo()
    monkeypatch.setattr(F.head_train, "RUNS", 2)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    assert F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,), tree=lambda: {**tree, "web/app.ts": "2"})["decision"] == "continue"
    with pytest.raises(F.FoldRefusal, match="code changed"):
        F.test_year(inp, dataclasses.replace(first, tree=lambda: {**tree, "vanta/walkforward.py": "2"}), Encoder(), out)
    assert F.test_year(inp, dataclasses.replace(first, tree=lambda: dict(tree)), Encoder(), out).is_file()


def test_the_tree_is_read_from_git():
    from scripts import prism_fold as P

    class Out:
        stdout = "100644 blob abc123\tprism/fold.py\n100755 blob def456\t.githooks/pre-commit\n"

    assert P.head_tree(run=lambda *a, **k: Out()) == {"prism/fold.py": "abc123", ".githooks/pre-commit": "def456"}


def test_an_input_with_no_training_value_is_missing_for_the_whole_fold(tmp_path, monkeypatch):
    """D-14: empty in training but present later changes no score; a column with a few training values keeps the normal median."""
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    got = {}
    for name, later in (("absent", np.nan), ("present", 1e6)):
        inp = _inputs(tmp_path / name)
        train = pd.to_datetime(inp.rows["decision_date"]) < "2014-01-01"
        inp.rows["late"] = np.where(train, np.nan, later)
        inp.rows["few"] = np.where(train & (inp.rows.index % 7 == 0), 3.0, np.where(train, np.nan, 3.0))
        inp.cols = [*inp.cols, "late", "few"]
        out, spec = tmp_path / name / "out", _spec(tmp_path)
        folder = F.train_val(inp, spec, Encoder(), out)
        F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,))
        test = pd.read_parquet(F.test_year(inp, spec, Encoder(), out))
        prep = json.loads((folder / "head.pt.prep.json").read_text())
        assert json.loads((folder / "run_record.json").read_text())["empty_columns"] == ["late"] == prep["empty"]
        assert prep["medians"]["few"] == 3.0 and prep["medians"]["late"] == 0.0
        got[name] = (_val(folder)["score"].to_numpy(), test["score"].to_numpy())
    for a, b in zip(got["absent"], got["present"]):
        np.testing.assert_array_equal(a, b)
    with pytest.raises(F.FoldRefusal, match="D-14"):
        F.train_val(_inputs(tmp_path / "x"), _spec(tmp_path, empty_inputs=None), Encoder(), tmp_path / "x" / "out")


def test_two_run_folders_with_the_same_weights_are_refused(base, tmp_path, monkeypatch):
    _, inp, folder = base
    monkeypatch.setattr(F.head_train, "RUNS", 2)
    for r in range(2):
        target = F.run_dir(tmp_path, 2015, 20, r)
        target.mkdir(parents=True)
        (target / "val_scores.parquet").write_bytes((folder / "val_scores.parquet").read_bytes())
        (target / "head.pt").write_bytes((folder / "head.pt").read_bytes())
        rec = json.loads((folder / "run_record.json").read_text())
        (target / "run_record.json").write_text(json.dumps({**rec, "run": r}))
    with pytest.raises(F.FoldRefusal, match="same weights"):
        F.decide(lambda h, end: inp, tmp_path, years=(2015,), horizons=(20,))


def test_the_tree_is_read_once_before_the_fits_and_decide_records_its_commit(base, tmp_path, monkeypatch):
    _, inp, _ = base
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    start = {p: "1" for p in [*F.imported_paths(), "kg/sector_map.csv"]}
    reads = []

    def moving():                                     # a commit lands after the stage has started
        reads.append(1)
        return dict(start) if len(reads) == 1 else {**start, "prism/head_train.py": "2"}

    out = tmp_path / "out"
    folder = F.train_val(inp, _spec(tmp_path, tree=moving), Encoder(), out)
    assert len(reads) == 1 and json.loads((folder / "run_record.json").read_text())["code"]["files"]["prism/head_train.py"] == "1"
    doc = F.decide(lambda h, end: inp, out, years=(2015,), horizons=(20,), tree=lambda: dict(start), code_commit="f" * 40)
    assert json.loads((out / "decision.json").read_text())["code_commit"] == doc["code_commit"] == "f" * 40
