"""L4 TESTER: the one test opening, the committed split, and the second file. Synthetic files only."""

import pytest

from llm import evaluate as ev
from tests.test_L4_part_a import TEST_IDS, World


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_the_committed_split_loads_as_100_test_and_20_development_items():
    s = ev.load_split()
    assert (len(s["test"]), len(s["tune"]), len(s["test"] & s["tune"])) == (100, 20, 0)
    assert set(s["hashes"]) == {"gold_test", "gold_dev", "items"}


def test_an_edited_split_is_refused_and_windows_line_ends_are_not_an_edit(w):
    good = w.split_csv.read_bytes().replace(b"\r\n", b"\n")
    w.split_csv.write_bytes(good.replace(b"\n", b"\r\n"))
    assert ev.load_split(w.split_csv, w.split_json)["test"] == set(TEST_IDS)
    w.split_csv.write_bytes(good.replace(b"t00,test", b"t00,tune"))
    with pytest.raises(ev.EvalRefused):
        ev.load_split(w.split_csv, w.split_json)


@pytest.mark.parametrize("role", ["dev", "train"])
def test_a_single_locked_item_cannot_be_scored_under_another_role(w, role):
    assert w.run(role=role) == 3 and not w.log.exists() and not w.out.exists()


def test_a_changed_item_file_is_refused_without_using_the_opening(w):
    w.items.write_bytes(w.items.read_bytes() + b"extra,text\n")
    assert w.run() == 3 and not w.log.exists()


def test_second_labels_after_the_opening_are_refused_for_a_copy_of_the_gold_too(w):
    assert w.run() in (0, 1)
    stored = w.out.read_bytes()
    copy = w.dir / "copy.csv"
    copy.write_bytes(w.labels.read_bytes())
    w.out = w.dir / "again.json"
    assert w.run("--second", w.second(), gold=copy) == 3
    assert not w.out.exists() and (w.dir / "report.json").read_bytes() == stored and len(w.log.read_text().splitlines()) == 1


@pytest.mark.xfail(strict=True, reason="TESTER F1: --out is first opened after the opening is logged; a bad path loses the one test result")
def test_a_report_path_that_cannot_be_written_does_not_use_up_the_test_opening(w):
    w.out = w.dir / "no_such_folder" / "report.json"
    try:
        w.run()
    except OSError:
        pass
    assert not w.log.exists()


def test_a_wrong_label_file_is_refused_without_using_the_opening(w):
    w.labels.write_bytes(w.labels.read_bytes().replace(b"order_win", b"mna", 1))
    assert w.run() == 3 and not w.log.exists() and not w.out.exists()


@pytest.mark.parametrize("flag", ["--split", "--split-csv", "--test-log", "--log-path"])
def test_the_command_line_cannot_swap_the_split_or_the_log(w, flag):
    with pytest.raises(SystemExit):
        w.run(flag, "x")
    assert not w.log.exists()


@pytest.mark.xfail(strict=True, reason="TESTER F2: a value outside the schema in the second file is scored as a disagreement, not refused")
def test_a_typo_in_the_second_file_is_refused(w):
    rows = {i: dict(w.gold_rows[i]) for i in TEST_IDS[:4]}
    rows[TEST_IDS[0]]["magnitude"] = "materail"
    assert w.run("--second", w.second(rows)) == 3
