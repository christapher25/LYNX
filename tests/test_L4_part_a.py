"""L4 Part A: single annotator, optional second file without adjudication, the locked split enforced. Synthetic files only, tmp_path only."""
import csv
import hashlib
import json
from pathlib import Path

import pytest

import tests.test_llm_eval as D
from llm import evaluate as ev
from scripts import llm_evaluate as cli

g, p = D.g, D.p
TEST_IDS = [f"t{k:02d}" for k in range(12)]
TUNE_IDS = ["u1", "u2"]
LAB = [c for c in D.LAB_COLS]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def label_row(i, row, who="CT"):
    return {"item_id": i, "labeller": who, "flag": "", "note": "", "labelled_at": "x", **{k: v for k, v in row.items() if k != "text"}}


def lf_sha(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class World:
    def __init__(self, tmp_path):
        self.dir = tmp_path
        self.gold_rows = {i: (g("order_win") if k < 7 else g("mna") if k < 9 else g()) for k, i in enumerate(TEST_IDS)}
        self.labels, self.items, self.pred = tmp_path / "labels.csv", tmp_path / "items.csv", tmp_path / "pred.csv"
        D.write_csv(self.labels, LAB, [label_row(i, r) for i, r in self.gold_rows.items()])
        D.write_csv(self.items, ["item_id", "text"], [{"item_id": i, "text": D.TEXT} for i in TEST_IDS + TUNE_IDS])
        D.write_csv(self.pred, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **p("order_win")} for i in TEST_IDS[:7]])
        split_csv, split_json = tmp_path / "split.csv", tmp_path / "split.json"
        D.write_csv(split_csv, ["item_id", "split"], [{"item_id": i, "split": "tune"} for i in TUNE_IDS] + [{"item_id": i, "split": "test"} for i in TEST_IDS])
        split_json.write_text(json.dumps({"sha256": {"docs/llm/label_split_v1.csv": lf_sha(split_csv), "data/labeling/labels_test.csv (its 100 rows)": sha(self.labels),
                                                     "data/labeling/items.csv": sha(self.items)}}))
        self.split_csv, self.split_json = split_csv, split_json
        self.split, self.log, self.out = ev.load_split(split_csv, split_json), tmp_path / "log.jsonl", tmp_path / "report.json"

    def ledger(self, status=None):
        return D.synthetic_ledger(self.labels, self.pred, status, input_sha=self.split["hashes"]["items"])

    def run(self, *extra, role="test", gold=None, out=True, ledger=True):
        args = ["--gold", str(gold or self.labels), "--items", str(self.items), "--pred", str(self.pred), "--role", role, "--bootstrap", "20"]
        args += ["--out", str(self.out)] if out else []
        if ledger and role == "test":
            path = ledger if isinstance(ledger, str) else self.ledger()
            Path(path).with_name("events.parquet").write_bytes(self.pred.read_bytes())         # the run's own table
            args += ["--ledger", path]
        args += ["--invariance", str(self.dir / "invariance.json")] if ledger and role == "test" else []
        return cli.main(args + [str(x) for x in extra], invariance_changes=[], log_path=self.log, split=self.split)

    def report(self):
        return json.loads(self.out.read_text())

    def second(self, rows=None, who="XY"):
        path = self.dir / "second.csv"
        rows = rows if rows is not None else {i: self.gold_rows[i] for i in TEST_IDS[:4]}
        D.write_csv(path, LAB, [label_row(i, r, who) for i, r in rows.items()])
        return path


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_without_a_second_file_the_report_says_single_annotator_and_nothing_blocks(w, capsys):
    assert w.run() in (0, 1)
    assert w.report()["annotators"] == "single annotator, agreement not measured"
    assert "single annotator, agreement not measured" in capsys.readouterr().out
    assert len(w.log.read_text().splitlines()) == 1 and w.report()["span_verbatim"] == 1.0          # the text came from the items file


def test_a_second_file_gives_kappa_and_n_per_field_over_the_items_both_labelled(w, capsys):
    rows = {TEST_IDS[0]: g("order_win"), TEST_IDS[1]: g("mna"), TEST_IDS[7]: g("mna"), TEST_IDS[9]: g("order_win"), "zz": g()}
    assert w.run("--second", w.second(rows)) in (0, 1)
    a = w.report()["annotators"]
    assert a["items"] == 4 and a["fields"]["event_type"]["n"] == 3 and a["fields"]["is_event"]["n"] == 4
    from tools.labeling import agreement
    ref = agreement.report(w.labels, w.dir / "second.csv")
    for f in ("is_event", *ev.FIELDS):
        assert a["fields"][f]["human_kappa"] == ref[f]["kappa"]
    assert "event_type" in a["below_0.6"]                                                        # reported, and the run still went through
    assert "kappa" in capsys.readouterr().out


def test_gold_is_always_the_first_file(w):
    w.run("--second", w.second({i: g("litigation") for i in TEST_IDS}))
    assert w.report()["per_type"]["order_win"]["gold"] == 7


def test_there_is_no_adjudication_input():
    assert not any(hasattr(ev, n) for n in ("load_adjudicated", "ADJ_COLUMNS", "human_ceiling"))


def test_types_under_five_gold_items_are_not_evaluated(w, capsys):
    w.run()
    r = w.report()
    assert r["per_type"]["mna"] == {"gold": 2, "predicted": 0, "status": "not evaluated"} and r["intervals"]["per_type_f1"]["mna"] is None
    assert "f1" in r["per_type"]["order_win"] and "mna" in r["not_evaluated"] and "order_win" not in r["not_evaluated"]
    out = capsys.readouterr().out
    assert "not evaluated" in out and "(n=7)" in out


def test_no_material_prediction_shows_its_count_and_fails_the_bar(w, capsys):
    D.write_csv(w.pred, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": TEST_IDS[0], **p("order_win", mag="minor")}])
    assert w.run() == 1
    assert w.report()["pass_bar"]["material_precision"] == "FAIL" and "(n=0)" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["missing", "extra", "edited", "items"])
def test_a_test_run_refuses_other_ids_or_a_changed_file_and_logs_nothing(w, change, capsys):
    if change == "missing":
        D.write_csv(w.labels, LAB, [label_row(i, r) for i, r in list(w.gold_rows.items())[1:]])
    elif change == "extra":
        D.write_csv(w.labels, LAB, [label_row(i, r) for i, r in {**w.gold_rows, "zz": g()}.items()])
    elif change == "edited":
        D.write_csv(w.labels, LAB, [label_row(i, g()) for i in TEST_IDS])
    else:
        D.write_csv(w.items, ["item_id", "text"], [{"item_id": i, "text": "changed"} for i in TEST_IDS])
    assert w.run() == 3 and not w.log.exists() and not w.out.exists()
    assert "refused" in capsys.readouterr().err


def test_a_test_run_needs_the_items_file(w):
    args = ["--gold", str(w.labels), "--pred", str(w.pred), "--role", "test"]
    assert cli.main(args, log_path=w.log, split=w.split) == 3 and not w.log.exists()


@pytest.mark.parametrize("role", ["dev", "train"])
def test_no_other_role_may_score_a_test_id(w, role):
    assert w.run(role=role) == 3 and not w.out.exists()
    tune = w.dir / "tune.csv"
    D.write_csv(tune, LAB, [label_row(i, g("mna")) for i in TUNE_IDS])
    D.write_csv(w.pred, ["seq_id", *ev.FIELDS, "source_span"], [])
    assert w.run(role=role, gold=tune) == 1


def test_second_labels_after_the_opening_change_nothing_stored(w, capsys):
    w.run()
    before, log = w.out.read_bytes(), w.log.read_bytes()
    w.out = w.dir / "other.json"
    assert w.run("--second", w.second()) == 3 and not w.out.exists() and w.log.read_bytes() == log
    w.out = w.dir / "report.json"
    assert w.run() == 3 and w.out.read_bytes() == before                                         # a stored report is never overwritten
    assert "stored result" in capsys.readouterr().err


def test_a_bad_second_file_is_refused_before_the_opening(w):
    bad = w.dir / "bad.csv"
    bad.write_text("item_id\nt00\n")
    assert w.run("--second", bad) == 3 and not w.log.exists()
    twice = w.dir / "twice.csv"
    D.write_csv(twice, LAB, [label_row(TEST_IDS[0], g("mna"), "XY")] * 2)
    assert w.run("--second", twice) == 3 and not w.log.exists()


def test_the_default_split_is_the_committed_one():
    split = ev.load_split()
    assert len(split["test"]) == 100 and len(split["tune"]) == 20
    assert split["hashes"]["gold_test"].startswith("0c4259ed") and split["hashes"]["items"].startswith("1bbc9d90")


def test_an_edited_split_file_is_refused(w):
    w.split_csv.write_text(w.split_csv.read_text() + "extra,test\n")
    with pytest.raises(ev.EvalRefused):
        ev.load_split(w.split_csv, w.split_json)


def test_the_split_cannot_be_swapped_from_outside_and_the_default_is_the_committed_file(w, capsys, monkeypatch):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "split" not in capsys.readouterr().out.lower().replace("label_split_v1", "")
    with pytest.raises(SystemExit):
        cli.main(["--gold", "a", "--pred", "b", "--role", "test", "--split", str(w.split_csv)])
    src = (Path(cli.__file__).read_text(encoding="utf-8") + Path(ev.__file__).read_text(encoding="utf-8"))
    assert "environ" not in src and "getenv" not in src
    assert ev.load_split()["sha256"] == "465f75d6de9632177ab858a817157015d4db488d289c7f521511d0bc4d7350a4"


def test_the_report_records_the_split_it_used(w):
    w.run()
    assert w.report()["split_sha256"] == w.split["sha256"] == lf_sha(w.split_csv)


def test_an_adjudication_file_is_refused(w, capsys):
    assert w.run("--adjudicated", w.labels) == 3 and not w.log.exists()
    assert "no adjudication" in capsys.readouterr().err


@pytest.mark.parametrize("ids", [TEST_IDS[1:], TEST_IDS + ["zz"]])
def test_the_ids_are_compared_on_their_own_even_when_the_file_hash_matches(w, ids):
    D.write_csv(w.labels, LAB, [label_row(i, w.gold_rows.get(i, g())) for i in ids])
    D.write_csv(w.pred, ["seq_id", *ev.FIELDS, "source_span"], [])
    w.split["hashes"]["gold_test"] = sha(w.labels)
    assert w.run() == 3 and not w.log.exists()


def test_a_test_run_needs_the_extraction_ledger(w, capsys):
    assert w.run(ledger=False) == 3 and not w.log.exists() and not w.out.exists()
    assert "--ledger" in capsys.readouterr().err


@pytest.mark.parametrize("change", ["short", "extra", "twice", "status", "not_the_predictions"])
def test_a_ledger_that_is_not_this_run_is_refused_before_the_opening(w, change):
    path = Path(w.ledger())
    lines = path.read_text().splitlines()
    if change == "short":
        lines = lines[1:]
    elif change == "extra":
        lines.append(json.dumps({"id": "zz", "status": "non_event"}))
    elif change == "twice":
        lines.append(json.dumps({"id": TEST_IDS[-1], "status": "refused"}))
    elif change == "status":
        lines[-1] = json.dumps({"id": TEST_IDS[-1], "status": "maybe"})
    else:
        lines[0] = json.dumps({"id": TEST_IDS[0], "status": "refused"})                     # it has a prediction
    path.write_text("\n".join(lines) + "\n")
    assert w.run(ledger=str(path)) == 3 and not w.log.exists()


def test_unanswered_items_are_counted_and_scored_as_wrong_for_information_only(w, capsys):
    w.run()
    clean = w.report()
    w.out, w.log = w.dir / "r2.json", w.dir / "log2.jsonl"
    status = {TEST_IDS[7]: "refused", TEST_IDS[9]: "answer_cut", TEST_IDS[10]: "dropped", TEST_IDS[11]: "refused"}    # 7 is a gold event
    w.run(ledger=w.ledger(status))
    r = w.report()
    u = r["unanswered"]
    assert u["counts"] == {"dropped": 1, "refused": 2, "answer_cut": 1} and u["gold_non_event"] == 3
    assert r["macro_f1"] == clean["macro_f1"] and r["pass_bar"] == clean["pass_bar"]          # the judged figures do not move
    assert u["macro_f1_counted_wrong"] < r["macro_f1"] and u["note"] == "for information, not judged"
    assert clean["unanswered"]["macro_f1_counted_wrong"] == clean["macro_f1"]
    assert "for information, not judged" in capsys.readouterr().out
