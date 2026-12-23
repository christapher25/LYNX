"""R27-INPUTS: the frozen inputs of a P3 fold (tasks/R27-FOLD.md items 15, 16, a to d; VERIFIER's conditions in
reports/R27-FOLD-inputs-judgement.md). Synthetic data only: no real price, label or checkpoint is read."""
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("torch")

from kg import edges as kg_edges  # noqa: E402
from prism import corpus, fold as F, fold_inputs as I  # noqa: E402
from tests.test_R27_fold import (PAIRS, SESSIONS, SYMBOLS, Encoder, _B1, _edge_table, _inputs, _manifest, _spec)  # noqa: E402


pq_read = pd.read_parquet


def _write_market(tmp, factor=0.5, raw_scale=None):
    """Adjusted files (with their raw columns) and one corporate action, as data/ holds them."""
    adj, act = tmp / "adj", tmp / "act"
    adj.mkdir(parents=True, exist_ok=True)
    act.mkdir(exist_ok=True)
    for i, sym in enumerate(SYMBOLS):
        rng = np.random.default_rng(i)
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(SESSIONS))))
        raw = np.full(len(SESSIONS), 100.0 + i)
        if raw_scale and sym == "S02":
            raw[raw_scale] *= 2
        pd.DataFrame({"DATE": pd.to_datetime(SESSIONS), "ADJ_OPEN": c, "ADJ_HIGH": c * 1.01, "ADJ_LOW": c * 0.99, "ADJ_CLOSE": c,
                      "ADJ_VOLUME": rng.integers(1000, 9000, len(c)).astype(float), "OPEN": raw, "HIGH": raw + 1, "LOW": raw - 1,
                      "CLOSE": raw, "VOLUME": raw * 10}).to_parquet(adj / f"{sym}.parquet", index=False)
    pd.DataFrame({"ex_date": [pd.Timestamp("2011-03-01")], "adjustment_factor": [factor]}).to_parquet(act / "S00.parquet", index=False)
    return adj, act


def _kg(tmp, adj, act, history=None):
    kg_dir = tmp / "kg_two"
    if not kg_dir.exists():
        history = history or kg_edges.history_fingerprint(kg_edges.read_raw(adj), kg_edges.read_actions(act), pd.Timestamp("2018-01-01"))
        for rel in ("same_sector", "corr_knn"):
            kg_edges.write_edges(_edge_table(PAIRS), rel, kg_dir, "v1", data_through="2017-12-31", code_commit="abc", history_fingerprint=history)
    return kg_dir


def _prepare(tmp, b1=None, version="f1", **kw):
    adj, act = _write_market(tmp)
    args = dict(b1=b1 or _B1(_inputs(tmp).rows), adjusted_dir=adj, actions_dir=act, kg_dir=_kg(tmp, adj, act), kg_version="v1",
                relations=("same_sector", "corr_knn"), code_commit="c" * 40, tree=dict)
    args.update(kw)
    return I.prepare(tmp / "inputs", version, **args)


@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("frozen")
    return tmp, _prepare(tmp)


def _copy(frozen, tmp_path):
    tmp, folder = frozen
    out = tmp_path / "frozen"
    shutil.copytree(folder, out)
    return out


def _load(folder, frozen, year=2015, h=20, *, labels=True, end=None, **kw):
    return I.load(folder, h, end or F.data_end(year), kg_dir=frozen[0] / "kg_two", labels=labels, **kw)


def _fold_spec(tmp, **kw):
    return _spec(tmp, relations=("same_sector", "corr_knn"), corr_knn_direction="target_to_source", **kw)


def test_prepare_writes_one_folder_with_a_manifest_of_every_file(frozen):
    _, folder = frozen
    doc = json.loads((folder / "manifest.json").read_text())
    got = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {"manifest.json"}
    assert got == set(doc["files"]) and {"rows.parquet", "sessions.parquet", "bars.parquet", "labels/h20/2014.parquet"} <= got
    assert {f"{y}-01-01" for y in range(2016, 2028)} <= set(doc["history"])
    assert doc["code_commit"] == "c" * 40 and set(doc["edge_files"]) == {"same_sector__v1.parquet", "corr_knn__v1.parquet"}
    assert not folder.with_name(folder.name + ".partial").exists()
    rows = pd.read_parquet(folder / "rows.parquet")
    assert rows["decision_date"].max() < pd.Timestamp("2026-01-01") and "y_net" not in rows and "atr_pct_20" in rows


def test_a_second_prepare_into_the_same_version_is_refused_and_an_unfinished_folder_is_never_repaired(tmp_path):
    folder = _prepare(tmp_path)
    before = (folder / "manifest.json").read_bytes()
    with pytest.raises(F.FoldRefusal, match="exists"):
        _prepare(tmp_path)
    assert (folder / "manifest.json").read_bytes() == before
    (tmp_path / "inputs" / "f2.partial").mkdir()
    with pytest.raises(F.FoldRefusal, match="exists"):
        _prepare(tmp_path, version="f2")
    (folder / "manifest.json").unlink()                                              # no manifest: unfinished
    with pytest.raises(F.FoldRefusal, match="manifest"):
        I.load(folder, 20, F.data_end(2015), kg_dir=tmp_path / "kg_two", labels=True)


@pytest.mark.parametrize("name", ["rows.parquet", "bars.parquet", "sessions.parquet", "labels/h20/2013.parquet"])
def test_a_changed_or_missing_file_is_refused(frozen, tmp_path, name):
    folder = _copy(frozen, tmp_path)
    frame = pd.read_parquet(folder / name)
    pd.concat([frame, frame.iloc[:1]]).to_parquet(folder / name, index=False)
    with pytest.raises(F.FoldRefusal, match="changed"):
        _load(folder, frozen)
    (folder / name).unlink()
    with pytest.raises(F.FoldRefusal, match="missing"):
        _load(folder, frozen)


def test_an_extra_file_is_refused(frozen, tmp_path):
    folder = _copy(frozen, tmp_path)
    (folder / "labels" / "h20" / "2026.parquet").write_bytes(b"x")
    with pytest.raises(F.FoldRefusal, match="extra"):
        _load(folder, frozen)


def test_the_hash_is_of_the_bytes_that_were_parsed(frozen, tmp_path, monkeypatch):
    folder, real, seen = _copy(frozen, tmp_path), Path.read_bytes, []
    monkeypatch.setattr(Path, "read_bytes", lambda p: (seen.append(p), real(p))[1])
    monkeypatch.setattr(I.pd, "read_parquet", lambda src, **kw: (_ for _ in ()).throw(AssertionError("a second read of " + str(src)))
                        if isinstance(src, (str, Path)) else pq_read(src, **kw))
    _load(folder, frozen)
    assert [p.name for p in seen].count("rows.parquet") == 1



def test_no_row_bar_or_traded_day_at_or_after_the_end_is_returned(frozen):
    inp = _load(frozen[1], frozen, 2014)                                              # condition 2
    end = pd.Timestamp("2014-01-01")
    assert pd.to_datetime(inp.rows["decision_date"]).max() < end and len(inp.rows)
    assert max(s.dates.max() for s in inp.series.values()) < np.datetime64("2014-01-01")
    assert max(inp.traded) < end.date() and inp.raw == {} and inp.actions.empty
    assert inp.series["S03"].values.shape == corpus._frame_to_series(
        pd.read_parquet(frozen[0] / "adj" / "S03.parquet").query("DATE < '2014-01-01'"), corpus.NSE_COLUMNS, "S03").values.shape


def test_train_val_opens_no_label_of_its_test_year_or_later(frozen, tmp_path, monkeypatch):
    real, opened = I._read_bytes, []
    monkeypatch.setattr(I, "_read_bytes", lambda p: (opened.append(Path(p).as_posix()), real(p))[1])
    inp = _load(frozen[1], frozen, 2015)
    years = sorted(int(Path(p).stem) for p in opened if "/labels/" in p)
    assert years and max(years) == 2014 and all("/labels/h20/" in p for p in opened if "/labels/" in p)
    assert inp.rows["y_net"].notna().any()


def test_test_coverage_and_decide_open_no_label_file(frozen, tmp_path, monkeypatch):
    real = I._read_bytes

    def no_labels(p):
        assert "labels" not in Path(p).parts, f"label file opened: {p}"
        return real(p)

    monkeypatch.setattr(I, "_read_bytes", no_labels)
    inp = _load(frozen[1], frozen, end=F.data_end(2016), labels=False)                 # condition 1
    assert "y_net" not in inp.rows and "label_end_date" not in inp.rows and len(inp.rows)
    _load(frozen[1], frozen, labels=False, with_rows=False)


def test_the_labels_equal_the_live_loaders_for_the_same_rows(frozen):
    from scripts import prism_fold as P
    tmp, folder = frozen
    b1 = _B1(_inputs(tmp).rows)
    _, live, cols = P.b1_rows(20, F.data_end(2015), b1, bars=lambda s: pd.read_parquet(tmp / "adj" / f"{s}.parquet"))
    got = _load(folder, frozen, 2015).rows                                            # condition 4
    keys = ["decision_date", "symbol"]
    live, got = (f.assign(decision_date=pd.to_datetime(f["decision_date"])).sort_values(keys).reset_index(drop=True) for f in (live, got))
    for c in ["y_net", "atr_pct_20", *cols]:
        np.testing.assert_allclose(got[c].to_numpy(float), live[c].to_numpy(float), err_msg=c)
    assert (pd.to_datetime(got["label_end_date"]).to_numpy() == pd.to_datetime(live["label_end_date"]).to_numpy()).all()


def test_prepare_says_nothing_about_labels(tmp_path, capsys):
    from loguru import logger
    said = []

    class Loud(_B1):
        def _labels(self, cands, h, sessions):
            logger.info("LEAK 123")
            print("LEAK 456")
            return super()._labels(cands, h, sessions)

    sink = logger.add(said.append, format="{message}")
    try:
        folder = _prepare(tmp_path, b1=Loud(_inputs(tmp_path).rows))                  # condition 5
        logger.info("heard again")
    finally:
        logger.remove(sink)
    out = capsys.readouterr()
    assert "LEAK" not in "".join(said) + out.out + out.err and "heard again" in "".join(said)
    text = (folder / "manifest.json").read_text()
    assert "y_net" not in text and set(json.loads(text)["row_counts"]) == {"rows.parquet", "sessions.parquet", "bars.parquet"}
    assert isinstance(folder, Path)


def test_a_labeller_error_carries_no_value_and_leaves_no_finished_folder(tmp_path):
    class Broken(_B1):
        def _labels(self, cands, h, sessions):
            raise ValueError("y_net was 0.1234")

    with pytest.raises(F.FoldRefusal) as e:
        _prepare(tmp_path, b1=Broken(_inputs(tmp_path).rows))
    assert "0.1234" not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__
    assert not (tmp_path / "inputs" / "f1").exists()


def test_prepare_refuses_a_missing_sidecar_and_edges_from_another_history(tmp_path):
    adj, act = _write_market(tmp_path / "a")
    kg_dir = _kg(tmp_path / "a", adj, act)
    next((kg_dir / "edges").glob("same_sector*.json")).unlink()
    with pytest.raises(F.FoldRefusal, match="sidecar"):
        _prepare(tmp_path / "a", kg_dir=kg_dir)
    adj, act = _write_market(tmp_path / "b")
    with pytest.raises(F.FoldRefusal, match="another price or corporate-action history"):
        _prepare(tmp_path / "b", kg_dir=_kg(tmp_path / "b", adj, act, history="0" * 64))
    assert not (tmp_path / "b" / "inputs" / "f1").exists()


def test_a_corrected_old_action_or_raw_price_changes_the_fingerprint(tmp_path):
    """The shape of the 2026-12 corrections: an old action gets another factor, one is added, a raw price row changes."""
    def history(tmp, **kw):
        adj, act = _write_market(tmp, **kw)
        return I.history_of(adj, act)

    base = history(tmp_path / "base")
    assert history(tmp_path / "same") == base
    assert history(tmp_path / "factor", factor=0.25)["2016-01-01"] != base["2016-01-01"]
    assert history(tmp_path / "price", raw_scale=10)["2016-01-01"] != base["2016-01-01"]


def test_a_stage_accepts_only_the_edge_files_prepare_checked(frozen, tmp_path):
    inp = _load(frozen[1], frozen)
    day = pd.Timestamp("2012-05-31").date()
    assert F.stage_edges(inp, ("corr_knn", "same_sector"), [day], {day: set(SYMBOLS)})[0][day]["corr_knn"]
    other = tmp_path / "kg"                                                            # rebuilt under the same version name
    for rel in ("same_sector", "corr_knn"):
        kg_edges.write_edges(_edge_table(PAIRS[:1]), rel, other, "v1", data_through="2017-12-31", code_commit="abc", history_fingerprint="h")
    inp.kg_dir = other
    for rel in ("same_sector", "corr_knn"):
        with pytest.raises(F.FoldRefusal, match="not the file prepare checked"):
            F.stage_edges(inp, (rel,), [day], {day: set(SYMBOLS)})
    shutil.rmtree(other / "edges")
    with pytest.raises(F.FoldRefusal, match="sidecar"):
        F.stage_edges(inp, ("same_sector",), [day], {day: set(SYMBOLS)})


def test_the_stages_run_from_the_folder_alone_and_record_its_manifest(frozen, tmp_path, monkeypatch):
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    tmp, folder = frozen
    shutil.copytree(tmp / "kg_two", tmp_path / "kg_two")
    shutil.copytree(folder, tmp_path / "frozen")
    frozen = (tmp_path, tmp_path / "frozen")                                           # no adjusted or actions folder anywhere near
    spec, out = _fold_spec(tmp_path), tmp_path / "out"
    run = F.train_val(_load(frozen[1], frozen), spec, Encoder(), out)
    sha = I.manifest_sha(frozen[1])
    assert json.loads((run / "run_record.json").read_text())["inputs_manifest_sha256"] == sha
    F.decide(lambda h, end: _load(frozen[1], frozen, end=end, labels=False, with_rows=False), out, years=(2015,), horizons=(20,))
    real = I._read_bytes
    monkeypatch.setattr(I, "_read_bytes", lambda p: pytest.fail("label opened") if "labels" in Path(p).parts else real(p))
    scores = pd.read_parquet(F.test_year(_load(frozen[1], frozen, end=F.data_end(2016), labels=False), spec, Encoder(), out))
    assert len(scores) and {d.year for d in scores["decision_date"]} == {2015}


def test_runs_of_another_frozen_folder_are_refused(frozen, tmp_path, monkeypatch):
    monkeypatch.setattr(F.head_train, "RUNS", 1)
    monkeypatch.setattr(F.wf, "rank_ic_by_date", lambda df: pd.Series([0.1]))
    spec, out = _fold_spec(tmp_path), tmp_path / "out"
    F.train_val(_load(frozen[1], frozen), spec, Encoder(), out)
    other = _load(frozen[1], frozen)
    other.manifest_sha = "0" * 64
    with pytest.raises(F.FoldRefusal, match="another frozen"):
        F.decide(lambda h, end: other, out, years=(2015,), horizons=(20,))
    F.decide(lambda h, end: _load(frozen[1], frozen), out, years=(2015,), horizons=(20,))
    with pytest.raises(F.FoldRefusal, match="inputs_manifest_sha256"):
        F.test_year(other, spec, Encoder(), out)


def test_a_late_label_across_the_test_start_changes_nothing(frozen, tmp_path):
    """Condition 3, h = 60: a validation-year label realised in the test year is purged, whatever it says."""
    got = []
    for name, value in (("a", 0.0), ("b", 1e6)):
        inp = _load(frozen[1], frozen, 2015, 60)
        late = pd.to_datetime(inp.rows["label_end_date"]) >= "2015-01-01"
        assert late.any()
        inp.rows.loc[late, "y_net"] = value
        folder = F.train_val(inp, _fold_spec(tmp_path, horizon=60), Encoder(), tmp_path / name)
        got.append(pd.read_parquet(folder / "val_scores.parquet"))
    pd.testing.assert_frame_equal(got[0], got[1])


def test_the_command_takes_the_frozen_folder_and_the_owners_values_only(frozen, tmp_path, capsys):
    from scripts import prism_fold as P
    calls = []
    deps = dict(check_gates=lambda **k: None, commit=lambda: "abc", tree=dict, loader=lambda *a, **k: calls.append("load"),
                encoder=lambda *a: Encoder())
    args = ["train-val", "--fold", "2015", "--horizon", "20", "--run", "0", "--encoder-manifest", "m.json", "--device", "cpu",
            "--out-root", str(tmp_path), "--atr-definition", "wilder20", "--empty-inputs", "missing", "--i-am-lead"]
    owner = ["--edge-types", "same_sector", "corr_knn", "--corr-direction", "target_to_source"]
    assert P.main(args + owner, **deps) == 2 and "--inputs" in capsys.readouterr().err
    folder = ["--inputs", str(frozen[1])]
    assert P.main(args + folder + ["--corr-direction", "source_to_target", "--edge-types", "same_sector", "corr_knn"], **deps) == 2
    assert "D-10" in capsys.readouterr().err
    assert P.main(args + folder + ["--corr-direction", "target_to_source", "--edge-types", "same_sector"], **deps) == 2
    assert "D-12" in capsys.readouterr().err and not calls

    def dirty():
        raise F.FoldRefusal("the working tree has changes")

    assert P.main(["prepare", "--i-am-lead", "--version", "x", "--kg-version", "v1"], **{**deps, "commit": dirty}) == 2
    assert "working tree" in capsys.readouterr().err


def test_the_command_runs_coverage_from_the_folder(frozen, tmp_path):
    from scripts import prism_fold as P
    manifest = _manifest(tmp_path, 2015)
    args = ["coverage", "--fold", "2015", "--horizon", "20", "--run", "0", "--encoder-manifest", str(manifest), "--inputs", str(frozen[1]),
            "--kg-dir", str(frozen[0] / "kg_two"), "--edge-types", "same_sector", "corr_knn", "--corr-direction", "target_to_source",
            "--device", "cpu", "--out-root", str(tmp_path / "out"), "--i-am-lead"]
    assert P.main(args, check_gates=lambda **k: None, commit=lambda: "abc", tree=dict, encoder=lambda *a: Encoder()) == 0
    assert (tmp_path / "out" / "fold2015" / "h20" / "coverage.csv").is_file()
