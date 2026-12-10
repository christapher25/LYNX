"""R27-L0: the hand-labelling tool, its sampler and the agreement report (synthetic data only)."""
from __future__ import annotations

import csv
import os
from pathlib import Path

import pandas as pd
import pytest

import config
from tools.labeling import agreement, label, sample

TEXT = "Acme Limited has bagged an order worth Rs. 53 crores from Indian Railways."
EVENT = dict(is_event="yes", event_type="order_win", polarity="1", magnitude="minor", horizon="medium",
             source_span="bagged an order worth Rs. 53 crores")
NOT_EVENT = dict(is_event="no", event_type="", polarity="", magnitude="", horizon="", source_span="")


def write_items(path, n=3):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["item_id", "text", "double"])
        w.writeheader()
        for i in range(n):
            w.writerow({"item_id": f"id{i}", "text": TEXT, "double": "yes" if i == 1 else "no"})
    return path


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def answers(*lines):
    """A scripted keyboard; running out of lines is a Ctrl+C."""
    it = iter(lines)

    def ask(prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise KeyboardInterrupt
    return ask


ONE_EVENT = ["y", "order_win", "+", "1", "3", "bagged an order", "n", ""]
ONE_NOT = ["n", "n", ""]


def run(tmp_path, *lines, n=3, **kw):
    items = tmp_path / "items.csv"
    if not items.exists():
        write_items(items, n)
    out = tmp_path / "labels.csv"
    label.run(items, out, "AB", ask=answers(*lines), say=lambda *a: None, **kw)
    return out


# --- vocabulary and the verbatim span ---------------------------------------------------------

def test_valid_rows_pass():
    assert label.validate(EVENT, TEXT) == []
    assert label.validate(NOT_EVENT, TEXT) == []


def test_the_18_event_types_are_v6():
    assert len(label.EVENT_TYPES) == 18 and label.EVENT_TYPES[-1] == "other"


@pytest.mark.parametrize("field,value", [
    ("event_type", "order_won"), ("event_type", ""), ("polarity", "2"), ("polarity", "positive"),
    ("magnitude", "large"), ("horizon", "weeks"), ("is_event", "maybe"), ("source_span", ""), ("source_span", "   ")])
def test_values_outside_the_vocabulary_fail(field, value):
    assert label.validate({**EVENT, field: value}, TEXT)


@pytest.mark.parametrize("span", ["bagged an order worth Rs. 54 crores", "Bagged an order", "bagged  an order"])
def test_source_span_must_be_an_exact_substring(span):
    assert label.validate({**EVENT, "source_span": span}, TEXT)


def test_not_an_event_carries_no_event_fields():
    assert label.validate({**NOT_EVENT, "polarity": "0"}, TEXT)


# --- the labelling session ----------------------------------------------------------------------

def test_a_paraphrased_span_is_asked_again(tmp_path):
    out = run(tmp_path, "y", "order_win", "+", "1", "3", "won an order", "bagged an order", "n", "")
    assert [r["source_span"] for r in read(out)] == ["bagged an order"]


def test_equals_takes_the_whole_text_and_numbers_pick_the_type(tmp_path):
    number = str(label.EVENT_TYPES.index("order_win") + 1)
    row = read(run(tmp_path, "y", number, "-", "2", "1", "=", "y", "unsure"))[0]
    assert (row["event_type"], row["polarity"], row["magnitude"], row["horizon"]) == ("order_win", "-1", "material", "immediate")
    assert row["source_span"] == TEXT and row["flag"] == "yes" and row["note"] == "unsure" and row["labeller"] == "AB"


def test_resume_after_an_interrupt(tmp_path):
    out = run(tmp_path, *ONE_EVENT, "y", "order_win")          # interrupted in the middle of the second item
    assert [r["item_id"] for r in read(out)] == ["id0"]
    out = run(tmp_path, *ONE_NOT, *ONE_NOT)
    assert [r["item_id"] for r in read(out)] == ["id0", "id1", "id2"]
    assert read(out)[0]["source_span"] == "bagged an order"      # the earlier label is untouched


def test_each_item_is_on_disk_before_the_next_is_shown(tmp_path):
    items, out, seen = write_items(tmp_path / "items.csv"), tmp_path / "labels.csv", []
    keys = answers(*ONE_NOT, *ONE_NOT, *ONE_NOT)

    def ask(prompt=""):
        seen.append(len(read(out)) if out.exists() else 0)
        return keys(prompt)
    label.run(items, out, "AB", ask=ask, say=lambda *a: None)
    assert seen == [0, 0, 0, 1, 1, 1, 2, 2, 2]


def test_skip_leaves_the_item_for_later_and_quit_stops(tmp_path):
    out = run(tmp_path, ":s", *ONE_NOT, ":q")
    assert [r["item_id"] for r in read(out)] == ["id1"]


def test_double_only_labels_just_the_shared_subset(tmp_path):
    out = run(tmp_path, *ONE_NOT, *ONE_NOT, double_only=True)
    assert [r["item_id"] for r in read(out)] == ["id1"]


def test_atomic_save_keeps_the_old_file_when_the_write_dies(tmp_path, monkeypatch):
    out = run(tmp_path, *ONE_EVENT)
    before = out.read_bytes()

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    monkeypatch.setattr(label, "RETRY_SECONDS", 0)
    run(tmp_path, *ONE_NOT)                       # no longer a crash: asks, and the scripted keyboard then ends
    assert out.read_bytes() == before


@pytest.mark.parametrize("change", [{"labeller": "CD"}, {"item_id": "nope"}, {"source_span": "not in the text"}])
def test_an_output_that_does_not_match_is_refused_and_left_alone(tmp_path, change):
    out = run(tmp_path, *ONE_EVENT)
    rows = read(out)
    rows[0].update(change)
    label.save(out, rows)
    before = out.read_bytes()
    with pytest.raises(ValueError):
        run(tmp_path, *ONE_NOT)
    assert out.read_bytes() == before


def test_duplicate_ids_in_the_input_are_refused(tmp_path):
    items = write_items(tmp_path / "items.csv", 1)
    with open(items, "a", encoding="utf-8", newline="") as f:
        f.write(f'id0,"{TEXT}",no\r\n')
    with pytest.raises(ValueError):
        label.run(items, tmp_path / "labels.csv", "AB", ask=answers(), say=lambda *a: None)


# --- never write into data/raw ------------------------------------------------------------------

def test_the_label_file_cannot_go_into_data_raw(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RAW_DATA_DIR", tmp_path / "raw")
    (tmp_path / "raw").mkdir()
    items = write_items(tmp_path / "items.csv", 1)
    with pytest.raises(ValueError):
        label.run(items, tmp_path / "raw" / "x" / "labels.csv", "AB", ask=answers(*ONE_NOT), say=lambda *a: None)
    with pytest.raises(ValueError):
        label.run(items, items, "AB", ask=answers(*ONE_NOT), say=lambda *a: None)
    assert list((tmp_path / "raw").iterdir()) == []


# --- sampling -----------------------------------------------------------------------------------

def archive(directory, reverse=False):
    directory.mkdir(exist_ok=True)
    rows = []
    for cat, n in (("Updates", 400), ("Credit Rating", 100), ("Resignation", 25), ("General Updates", 60),
                   ("General updates", 40), ("Rare One", 3), ("Rare Two", 4)):
        for i in range(n):
            rows.append({"PUBLISHED_AT": f"2024-01-{i % 28 + 1:02d} 10:00:00+05:30", "TICKER": "ACME", "ISIN": "X",
                         "COMPANY_NAME": "Acme", "CATEGORY": cat, "TEXT": f"{cat} text {i}", "SEQ_ID": f"{cat}{i}"})
    rows += [dict(rows[0]), {**rows[1], "TEXT": "   "}, {**rows[2], "TEXT": None}]
    if reverse:
        rows = rows[::-1]
    df = pd.DataFrame(rows)
    df.iloc[:300].to_parquet(directory / "announcements_a.parquet")
    df.iloc[300:].to_parquet(directory / "announcements_b.parquet")
    return directory


def draw(tmp_path, name, seed=7, reverse=False, n=100, double=10):
    src = archive(tmp_path / f"src_{name}", reverse)
    out = tmp_path / f"{name}.csv"
    sample.main(["--source", str(src), "--out", str(out), "--n", str(n), "--double", str(double),
                 "--seed", str(seed), "--min-stratum", "10"])
    return out


def test_the_sample_is_deterministic_with_the_seed(tmp_path):
    a, b = draw(tmp_path, "a"), draw(tmp_path, "b", reverse=True)
    assert a.read_bytes() == b.read_bytes()
    assert a.read_bytes() != draw(tmp_path, "c", seed=8).read_bytes()


def test_the_sample_is_stratified_by_category(tmp_path):
    rows = read(draw(tmp_path, "a"))
    assert len(rows) == 100 and len({r["item_id"] for r in rows}) == 100 and len({r["text"] for r in rows}) == 100
    assert sum(r["double"] == "yes" for r in rows) == 10
    assert all(r["text"].strip() for r in rows)
    cats = [r["category"].casefold() for r in rows]
    assert {"updates", "credit rating", "resignation", "general updates"} <= set(cats)
    assert any(c.startswith("rare") for c in cats)                       # the small categories are pooled, not dropped
    assert cats.count("resignation") > 100 * 25 / 632                    # square-root allocation lifts the small strata


def test_the_sampler_never_writes_into_data_raw_or_over_a_sample(tmp_path, monkeypatch):
    src = archive(tmp_path / "raw")
    monkeypatch.setattr(config, "RAW_DATA_DIR", src)
    listing = sorted(p.name for p in src.iterdir())
    with pytest.raises(ValueError):
        sample.main(["--source", str(src), "--out", str(src / "items.csv"), "--n", "10"])
    assert sorted(p.name for p in src.iterdir()) == listing
    done = tmp_path / "items.csv"
    done.write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError):
        sample.main(["--source", str(src), "--out", str(done), "--n", "10"])
    assert done.read_text(encoding="utf-8") == "keep"


def test_asking_for_more_than_there_is_fails(tmp_path):
    with pytest.raises(ValueError):
        draw(tmp_path, "a", n=5000)


# --- agreement ----------------------------------------------------------------------------------

def test_agreement_and_kappa(tmp_path):
    base = dict(flag="no", note="", labelled_at="t")
    a = [{**base, **EVENT, "item_id": "1", "labeller": "A"}, {**base, **NOT_EVENT, "item_id": "2", "labeller": "A"},
         {**base, **EVENT, "item_id": "3", "labeller": "A"}, {**base, **NOT_EVENT, "item_id": "4", "labeller": "A"},
         {**base, **EVENT, "item_id": "only_a", "labeller": "A"}]
    b = [{**base, **EVENT, "item_id": "1", "labeller": "B", "source_span": "an order worth"},
         {**base, **NOT_EVENT, "item_id": "2", "labeller": "B"},
         {**base, **NOT_EVENT, "item_id": "3", "labeller": "B"}, {**base, **NOT_EVENT, "item_id": "4", "labeller": "B"}]
    label.save(tmp_path / "a.csv", a)
    label.save(tmp_path / "b.csv", b)
    r = agreement.report(tmp_path / "a.csv", tmp_path / "b.csv")
    assert r["items"] == 4
    assert r["is_event"] == {"n": 4, "agree": 0.75, "kappa": 0.5}
    assert r["event_type"] == {"n": 1, "agree": 1.0, "kappa": None}      # one category only: kappa undefined, not zero
    assert r["source_span_overlap"] == {"n": 1, "agree": 1.0}


# --- round 2 (TESTER): linked corpus folders, and the warm-up -------------------------------------

def link(at, to):
    """A directory link: a junction on Windows (as data/raw/* are in a linked worktree), else a symlink."""
    to.mkdir(parents=True, exist_ok=True)
    at.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(to), str(at))
    else:
        os.symlink(to, at, target_is_directory=True)
    return at


def test_a_corpus_folder_that_is_a_link_is_still_part_of_data_raw(tmp_path, monkeypatch):
    raw, elsewhere = tmp_path / "raw", tmp_path / "main" / "raw" / "announcements"
    corpus = link(raw / "announcements", elsewhere)
    monkeypatch.setattr(config, "RAW_DATA_DIR", raw)
    monkeypatch.setattr(config, "ANNOUNCEMENTS_DIR", corpus)
    for out in (corpus / "items.csv", elsewhere / "items.csv", elsewhere.parent / "x.csv", raw / "ANNOUNCEMENTS" / "y.csv"
                if os.name == "nt" else raw / "announcements" / "y.csv"):
        with pytest.raises(ValueError):
            label.check_out_path(out, tmp_path / "in.csv")
    label.check_out_path(tmp_path / "main" / "labels.csv", tmp_path / "in.csv")


def test_the_sampler_does_not_write_into_its_source_folder(tmp_path):
    src = archive(tmp_path / "src")
    with pytest.raises(ValueError):
        sample.main(["--source", str(src), "--out", str(src / "sub" / "items.csv"), "--n", "30", "--double", "0", "--min-stratum", "10"])
    assert not (src / "sub").exists()


def test_the_warm_up_holds_no_double_item(tmp_path):
    for seed in range(20):
        rows = read(draw(tmp_path, f"s{seed}", seed=seed, n=60, double=30))
        assert all(r["double"] == "no" for r in rows[:sample.WARM_UP]) and sum(r["double"] == "yes" for r in rows) == 30


def test_more_doubles_than_items_after_the_warm_up_is_refused(tmp_path):
    with pytest.raises(ValueError):
        draw(tmp_path, "a", n=30, double=11)


# --- round 2 (LEAD): allow-list, a locked output file, atomic sample --------------------------------

def test_an_output_inside_a_repository_is_refused_except_the_labels_folder(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setattr(config, "LABELING_DIR", repo / "data" / "labeling")
    with pytest.raises(ValueError):
        label.check_out_path(repo / "tools" / "labels.csv", tmp_path / "in.csv")
    with pytest.raises(ValueError):
        label.check_out_path(Path(config.__file__).parent / "labels.csv", tmp_path / "in.csv")
    label.check_out_path(repo / "data" / "labeling" / "labels.csv", tmp_path / "in.csv")
    label.check_out_path(tmp_path / "elsewhere" / "labels.csv", tmp_path / "in.csv")


def locked(monkeypatch, times):
    """os.replace fails `times` times, as when Excel holds the file open; returns the call counter."""
    real, calls = os.replace, []

    def replace(a, b):
        calls.append(1)
        if len(calls) <= times:
            raise PermissionError("file open in another program")
        real(a, b)
    monkeypatch.setattr(label.os, "replace", replace)
    monkeypatch.setattr(label, "RETRY_SECONDS", 0)
    return calls


def test_a_briefly_locked_file_is_saved_on_retry_without_a_question(tmp_path, monkeypatch):
    locked(monkeypatch, 2)
    assert [r["item_id"] for r in read(run(tmp_path, *ONE_EVENT))] == ["id0"]


def test_a_locked_file_can_be_retried_by_the_labeller(tmp_path, monkeypatch):
    locked(monkeypatch, label.SAVE_TRIES)
    out = run(tmp_path, *ONE_EVENT, "", *ONE_NOT)
    assert [r["item_id"] for r in read(out)] == ["id0", "id1"]


@pytest.mark.parametrize("how", [(":q",), ()])      # :q, or Ctrl+C at the question
def test_quitting_on_a_locked_file_keeps_every_label_and_the_next_run_takes_them_up(tmp_path, monkeypatch, how):
    out = run(tmp_path, *ONE_EVENT)
    before = out.read_bytes()
    with monkeypatch.context() as m:
        locked(m, 10 ** 6)
        run(tmp_path, *ONE_NOT, *how)
    assert out.read_bytes() == before
    assert [r["item_id"] for r in read(tmp_path / "labels.unsaved.csv")] == ["id0", "id1"]
    run(tmp_path, *ONE_NOT)
    assert [r["item_id"] for r in read(out)] == ["id0", "id1", "id2"]
    assert not (tmp_path / "labels.unsaved.csv").exists()


def test_a_sample_that_dies_while_being_written_leaves_nothing_in_the_way(tmp_path, monkeypatch):
    def boom(*a):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(sample.os, "replace", boom)
        with pytest.raises(OSError):
            draw(tmp_path, "a")
    assert not (tmp_path / "a.csv").exists() and not list(tmp_path.glob("a.csv*"))


def test_every_linked_corpus_folder_is_protected_not_only_announcements(tmp_path, monkeypatch):
    raw, elsewhere = tmp_path / "raw", tmp_path / "other_disk" / "prices"
    link(raw / "bhavcopy", elsewhere)
    monkeypatch.setattr(config, "RAW_DATA_DIR", raw)
    monkeypatch.setattr(config, "ANNOUNCEMENTS_DIR", raw / "announcements")
    with pytest.raises(ValueError):
        label.check_out_path(elsewhere / "labels.csv", tmp_path / "in.csv")
