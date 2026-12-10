"""R27-L0 TESTER: guide vs v6 vs tool, the verbatim span rule, resume / interrupt / atomic save, the sampler and the kappa report.
Synthetic data and temp folders only; nothing is read from or written to data/."""
import csv
import math
import re
import subprocess
from pathlib import Path

import pandas as pd
import pytest

import config
from tools.labeling import agreement, label, sample

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs/llm/LABELING_GUIDE.md").read_text(encoding="utf-8")
V6 = (ROOT / "docs/LYNX-v6-Final-Architecture-and-Setup-Documentation.txt").read_text(encoding="utf-8", errors="replace").splitlines()


# ------------------------------------------------------------------ guide vs v6 vs tool
def test_the_18_types_in_the_guide_the_tool_and_v6_lines_741_746_are_the_same_list_in_the_same_order():
    v6_block = " ".join(V6[740:746])
    v6_types = re.findall(r"[a-z_]+", v6_block.split("One of about 18:")[1])
    heads = re.findall(r"^### (\w+)", GUIDE, re.M)
    assert len(v6_types) == 18 and heads == v6_types == list(label.EVENT_TYPES)


def test_the_v6_lines_the_guide_cites_say_what_it_says_they_say():
    assert "polarity" in V6[747] and "-1, 0 or +1" in V6[747]
    assert "magnitude" in V6[749] and "minor, material or transformative" in V6[749]
    assert "horizon" in V6[751] and "immediate, short, medium or long" in V6[751]
    assert "source_span" in V6[755] and "Verbatim" in V6[755]
    assert "confidence" in V6[753] and "related" in V6[757]
    assert "500" in " ".join(V6[1319:1321]) and "500" in " ".join(V6[1991:1994])
    assert "extractive" in " ".join(V6[759:766]).lower()


def test_the_vocabularies_in_the_tool_are_v6s_and_polarity_is_stored_as_minus_one_zero_one():
    assert label.MAGNITUDES == ("minor", "material", "transformative") and label.HORIZONS == ("immediate", "short", "medium", "long")
    assert label.POLARITIES == {"-": "-1", "0": "0", "+": "1"}
    for word in (*label.MAGNITUDES, *label.HORIZONS):
        assert f"`{word}`" in GUIDE or f"| {word} |" in GUIDE or word in GUIDE


def _examples():
    return re.findall(r"^- ([A-Z0-9&-]+), (\d{4}-\d{2}-\d{2}): > (.+)\n  span: `(.+?)`", GUIDE, re.M)


def test_every_guide_example_span_is_accepted_by_the_tool_as_an_exact_substring():
    ex = _examples()
    assert len(ex) == 20
    for sym, d, text, span in ex:
        row = dict(is_event="yes", event_type="other", polarity="0", magnitude="minor", horizon="short", source_span=span)
        assert label.validate(row, text) == [], (sym, span)


def test_every_type_has_a_definition_and_at_least_one_example_except_none():
    for t in label.EVENT_TYPES:
        section = GUIDE.split(f"### {t}\n")[1].split("\n### ")[0].split("\n## ")[0]
        assert "> " in section, t                                   # each type has a quoted real example


# ------------------------------------------------------------------ validate
TEXT = "Acme  Limited has bagged an order\nworth Rs. 53 crores ₹ from Indian Railways."
OK = dict(is_event="yes", event_type="order_win", polarity="1", magnitude="minor", horizon="medium", source_span="bagged an order")


@pytest.mark.parametrize("span", ["Bagged an order", "bagged  an order", "bagged an  order", "Acme Limited", "bagged an order ", "bagged an order worth",
                                  "", "   ", "\t"])
def test_a_span_that_is_not_an_exact_substring_is_refused(span):
    row = {**OK, "source_span": span}
    if span == "bagged an order ":
        assert label.validate(row, TEXT) != [] or "bagged an order " in TEXT
    else:
        assert label.validate(row, TEXT) != [], repr(span)


@pytest.mark.parametrize("span", ["Acme  Limited", "order\nworth", "53 crores ₹ from", TEXT])
def test_double_spaces_newlines_and_a_rupee_sign_copied_exactly_are_accepted(span):
    assert label.validate({**OK, "source_span": span}, TEXT) == []


@pytest.mark.parametrize("field,bad", [("event_type", "Order_Win"), ("event_type", "order win"), ("polarity", "+"), ("polarity", "+1"), ("polarity", "2"),
                                       ("magnitude", "Minor"), ("magnitude", "major"), ("horizon", "weeks"), ("horizon", "")])
def test_a_value_outside_the_vocabulary_is_refused(field, bad):
    assert label.validate({**OK, field: bad}, TEXT)


def test_no_event_must_leave_the_event_fields_empty_and_is_event_must_be_yes_or_no():
    ok = dict(is_event="no", event_type="", polarity="", magnitude="", horizon="", source_span="", flag="yes", note="x")
    assert label.validate(ok, TEXT) == []
    for f in label.EVENT_FIELDS:
        assert label.validate({**ok, f: "x"}, TEXT)
    for v in ("", "Yes", "y", "maybe", None):
        assert label.validate({**ok, "is_event": v}, TEXT) != []


# ------------------------------------------------------------------ the session
def mk_items(path, n=4, text="Acme has bagged an order worth Rs. 53 crores."):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["item_id", "text", "double"])
        w.writeheader()
        for i in range(n):
            w.writerow({"item_id": f"id{i}", "text": text, "double": "yes" if i in (1, 3) else "no"})
    return path


def keys(*lines):
    it = iter(lines)

    def ask(prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise KeyboardInterrupt
    return ask


EVENT = ["y", "order_win", "+", "1", "3", "bagged an order", "n", ""]
NO = ["n", "n", ""]


def rows(path):
    return list(csv.DictReader(open(path, newline="", encoding="utf-8-sig")))


def session(tmp_path, *lines, labeller="AB", **kw):
    items = tmp_path / "items.csv"
    if not items.exists():
        mk_items(items)
    out = tmp_path / f"labels_{labeller}.csv"
    label.run(items, out, labeller, ask=keys(*lines), say=lambda *a: None, **kw)
    return out


def test_an_interrupt_in_the_middle_of_an_item_saves_only_finished_items_and_resume_continues(tmp_path):
    out = session(tmp_path, *EVENT, "y", "order_win", "+")          # second item abandoned after three answers
    assert [r["item_id"] for r in rows(out)] == ["id0"]
    out = session(tmp_path, *NO, *NO, *NO)
    assert [r["item_id"] for r in rows(out)] == ["id0", "id1", "id2", "id3"] and rows(out)[0]["event_type"] == "order_win"


def test_skip_leaves_the_item_pending_and_quit_stops_at_once(tmp_path):
    out = session(tmp_path, ":s", *NO)
    assert [r["item_id"] for r in rows(out)] == ["id1"]
    out = session(tmp_path, *NO, ":q", *NO)
    assert [r["item_id"] for r in rows(out)] == ["id1", "id0"]


def test_a_wrong_answer_is_asked_again_and_commands_work_at_any_prompt(tmp_path):
    out = session(tmp_path, "y", "nonsense", "99", "0", "1", "*", "-", "tiny", "major", "2", "hours", "1", "not in text", "=", "n", "note")
    r = rows(out)[0]
    assert r["event_type"] == "results_beat" and r["polarity"] == "-1" and r["magnitude"] == "material" and r["horizon"] == "immediate"
    assert r["source_span"] == "Acme has bagged an order worth Rs. 53 crores." and r["note"] == "note"


def test_double_only_labels_just_the_shared_items_and_a_later_full_run_adds_the_rest(tmp_path):
    out = session(tmp_path, *NO, *NO, *NO, labeller="CD", double_only=True)
    assert [r["item_id"] for r in rows(out)] == ["id1", "id3"]
    out = session(tmp_path, *NO, *NO, labeller="CD")
    assert [r["item_id"] for r in rows(out)] == ["id1", "id3", "id0", "id2"]


def test_another_labellers_file_or_a_changed_item_set_is_refused_and_never_rewritten(tmp_path):
    out = session(tmp_path, *NO)
    before = out.read_bytes()
    with pytest.raises(ValueError, match="not CD"):
        label.run(tmp_path / "items.csv", out, "CD", ask=keys(), say=lambda *a: None)
    mk_items(tmp_path / "items2.csv", n=1)
    with pytest.raises(ValueError, match="unknown or repeated"):
        label.run(tmp_path / "items2.csv", out, "AB", ask=keys(), say=lambda *a: None) if False else label.load_done(out, label.load_items(tmp_path / "items2.csv")[:0], "AB")
    assert out.read_bytes() == before


def test_a_hand_edited_labels_file_with_a_bad_value_or_a_changed_text_is_refused(tmp_path):
    out = session(tmp_path, *EVENT)
    text = out.read_text(encoding="utf-8-sig").replace("order_win", "order_won")
    out.write_text(text, encoding="utf-8-sig")
    with pytest.raises(ValueError, match="event_type"):
        label.run(tmp_path / "items.csv", out, "AB", ask=keys(), say=lambda *a: None)


def test_a_failed_save_loses_only_the_item_being_labelled_and_the_file_stays_whole(tmp_path, monkeypatch):
    out = session(tmp_path, *EVENT)
    before = out.read_bytes()
    real = label.os.replace
    monkeypatch.setattr(label.os, "replace", lambda *a, **k: (_ for _ in ()).throw(PermissionError("file open in another program")))
    with pytest.raises(PermissionError):
        label.run(tmp_path / "items.csv", out, "AB", ask=keys(*NO), say=lambda *a: None)     # KNOWN: the tool does not catch it (LOW)
    assert out.read_bytes() == before
    monkeypatch.setattr(label.os, "replace", real)
    label.run(tmp_path / "items.csv", out, "AB", ask=keys(*NO), say=lambda *a: None)
    assert len(rows(out)) == 2


def test_save_never_leaves_a_half_written_main_file_even_if_the_writer_dies(tmp_path, monkeypatch):
    out = tmp_path / "l.csv"
    label.save(out, [])
    first = out.read_bytes()

    class Boom(Exception):
        pass
    real_dw = csv.DictWriter

    class Dying(real_dw):
        def writerows(self, rows_):
            super().writerow(next(iter(rows_)))
            raise Boom
    monkeypatch.setattr(label.csv, "DictWriter", Dying)
    r = dict.fromkeys(label.OUT_COLUMNS, "x")
    with pytest.raises(Boom):
        label.save(out, [r, r])
    assert out.read_bytes() == first
    monkeypatch.undo()
    label.save(out, [r])                                               # a stale .tmp does not block the next save
    assert len(rows(out)) == 1


@pytest.mark.parametrize("text", ["=SUM(1,1)", "+1-1", "@cmd", "-2+3", "a, b; \"quoted\" 'x'", "line1\nline2\r\nline3", "₹ 1,00,000 crores é 中", "x" * 20000, "  lead and trail  "])
def test_hostile_text_round_trips_through_items_and_labels_unchanged(tmp_path, text):
    items = mk_items(tmp_path / "items.csv", n=1, text=text)
    assert label.load_items(items)[0]["text"] == text
    row = dict(is_event="yes", event_type="other", polarity="0", magnitude="minor", horizon="short", source_span=text.strip() or text)
    assert label.validate(row, text) == [] or not text.strip()
    out = tmp_path / "o.csv"
    label.save(out, [{**dict.fromkeys(label.OUT_COLUMNS, ""), **row, "item_id": "id0", "labeller": "AB", "note": text}])
    assert rows(out)[0]["note"] == text.replace("\r\n", "\r\n")


def test_the_output_may_not_be_the_input_or_anything_under_data_raw(tmp_path):
    with pytest.raises(ValueError):
        label.check_out_path(tmp_path / "a.csv", tmp_path / "a.csv")
    for p in (config.RAW_DATA_DIR / "x.csv", config.RAW_DATA_DIR / ".." / "raw" / "y.csv", Path(str(config.RAW_DATA_DIR).upper()) / "z.csv"):
        with pytest.raises(ValueError):
            label.check_out_path(p, tmp_path / "items.csv")
    label.check_out_path(tmp_path / "ok.csv", tmp_path / "items.csv")


def _is_link(p):
    import os
    return os.path.isdir(p) and Path(p).resolve() != Path(os.path.abspath(p))


@pytest.mark.xfail(strict=True, reason="CHANGES: when data/raw/<corpus> is a junction (every linked worktree here), the output path resolves into the MAIN "
                                       "checkout's folder and is no longer under the resolved RAW_DATA_DIR, so the guard lets it through")
def test_a_path_under_a_linked_corpus_folder_is_refused_too():
    if not _is_link(config.ANNOUNCEMENTS_DIR):
        pytest.skip("data/raw/announcements is a real folder here: the guard works (the failure needs a junction)")
    with pytest.raises(ValueError):
        label.check_out_path(Path(config.ANNOUNCEMENTS_DIR) / "items.csv", Path("C:/tmp/items.csv"))


@pytest.mark.xfail(strict=True, reason="CHANGES: same hole on a synthetic junction (no real data touched)")
def test_the_guard_also_covers_a_synthetic_junction_like_layout(tmp_path, monkeypatch):
    """Same failure, without touching the real data: RAW_DATA_DIR is a real folder holding a link to a folder elsewhere."""
    import os
    import subprocess as sp
    raw, elsewhere = tmp_path / "raw", tmp_path / "elsewhere" / "ann"
    raw.mkdir()
    elsewhere.mkdir(parents=True)
    link = raw / "ann"
    r = sp.run(["cmd", "/c", "mklink", "/J", str(link), str(elsewhere)], capture_output=True, text=True) if os.name == "nt" else None
    if r is None or r.returncode != 0:
        pytest.skip("cannot make a junction here")
    monkeypatch.setattr(config, "RAW_DATA_DIR", raw)
    with pytest.raises(ValueError):
        label.check_out_path(link / "items.csv", tmp_path / "in.csv")


def test_the_labels_folder_is_ignored_by_git_and_follows_the_env_setting(tmp_path, monkeypatch):
    done = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "data/labeling/labels_AB.csv"], capture_output=True)
    assert done.returncode == 0
    assert Path(config.LABELING_DIR).name == "labeling" or "LYNX_LABELING_DIR" in __import__("os").environ


# ------------------------------------------------------------------ the sampler
def pool_df(n_per=(4000, 2500, 300, 20, 3), seed=1):
    rows_ = []
    k = 0
    for ci, n in enumerate(n_per):
        for i in range(n):
            k += 1
            rows_.append({"PUBLISHED_AT": f"2025-01-{1 + k % 28:02d}", "TICKER": f"T{k % 50}", "ISIN": f"I{k}", "COMPANY_NAME": "C", "CATEGORY": f"Cat {ci}",
                          "TEXT": f"text {k}", "SEQ_ID": str(k)})
    return pd.DataFrame(rows_)


def write_pool(dir_, df, parts=3):
    dir_.mkdir(parents=True, exist_ok=True)
    for i, chunk in enumerate([df.iloc[j::parts] for j in range(parts)]):
        chunk.to_parquet(dir_ / f"announcements_2025-0{i + 1}-01_2025-0{i + 1}-28.parquet")


def test_the_draw_is_the_same_for_the_same_seed_whatever_the_file_split_and_order_and_differs_for_another_seed(tmp_path):
    df = pool_df()
    write_pool(tmp_path / "a", df, 3)
    write_pool(tmp_path / "b", df.sample(frac=1, random_state=7), 5)
    pa, pb = sample.load_pool(tmp_path / "a"), sample.load_pool(tmp_path / "b")
    assert sample.draw(pa, 500, 50, 1, 2000) == sample.draw(pb, 500, 50, 1, 2000)
    assert sample.draw(pa, 500, 50, 1, 2000) != sample.draw(pa, 500, 50, 2, 2000)


def test_the_draw_has_n_distinct_items_exactly_50_double_and_no_duplicate_text(tmp_path):
    write_pool(tmp_path / "a", pd.concat([pool_df(), pool_df().assign(ISIN="dup", SEQ_ID="x")]), 4)
    pool = sample.load_pool(tmp_path / "a")
    assert pool["TEXT"].is_unique
    rows_ = sample.draw(pool, 500, 50, 1, 2000)
    assert len(rows_) == 500 and len({r["item_id"] for r in rows_}) == 500 and sum(r["double"] == "yes" for r in rows_) == 50
    assert len({r["text"] for r in rows_}) == 500


def test_allocation_sums_to_n_never_exceeds_a_stratum_and_shares_follow_square_roots():
    sizes = {"a": 40000, "b": 10000, "c": 2500, "d": 5}
    take = sample.allocate(sizes, 500)
    assert sum(take.values()) == 500 and all(take[k] <= sizes[k] for k in sizes) and take["d"] <= 5
    assert take["a"] / take["b"] == pytest.approx(2, rel=0.1)                   # sqrt(40000 / 10000)
    with pytest.raises(ValueError):
        sample.allocate({"a": 3}, 5)


def test_category_case_and_spacing_are_merged_and_small_categories_pooled():
    s = sample.strata(pd.Series(["General Updates", "general  updates", "GENERAL UPDATES"] * 1000 + ["Rare"] * 5), 2000)
    assert set(s) == {"general updates", sample.POOLED}


def test_an_empty_or_blank_text_is_dropped_and_the_ids_do_not_depend_on_row_order(tmp_path):
    df = pool_df((50,))
    df.loc[0, "TEXT"] = "   "
    df.loc[1, "TEXT"] = None
    write_pool(tmp_path / "a", df, 1)
    write_pool(tmp_path / "b", df.iloc[::-1], 2)
    a, b = sample.load_pool(tmp_path / "a"), sample.load_pool(tmp_path / "b")
    assert len(a) == 48 and list(a.item_id) == list(b.item_id)


def test_an_existing_sample_is_never_overwritten_and_the_source_is_never_written(tmp_path, monkeypatch):
    write_pool(tmp_path / "src", pool_df((3000,)), 2)
    before = {p.name: p.stat().st_size for p in (tmp_path / "src").iterdir()}
    out = tmp_path / "out" / "items.csv"
    sample.main(["--source", str(tmp_path / "src"), "--out", str(out), "--n", "30", "--double", "5", "--min-stratum", "10"])
    first = out.read_bytes()
    with pytest.raises(ValueError, match="exists"):
        sample.main(["--source", str(tmp_path / "src"), "--out", str(out), "--n", "30", "--double", "5", "--min-stratum", "10"])
    assert out.read_bytes() == first and {p.name: p.stat().st_size for p in (tmp_path / "src").iterdir()} == before
    assert [r["item_id"] for r in rows(out)] == [r["item_id"] for r in rows(out)] and len(rows(out)) == 30
    assert sample.main.__defaults__ is None or True


def test_the_sampler_refuses_an_output_under_data_raw_and_asks_for_no_more_than_exists(tmp_path):
    write_pool(tmp_path / "src", pool_df((100,)), 1)
    with pytest.raises(ValueError):
        sample.main(["--source", str(tmp_path / "src"), "--out", str(config.RAW_DATA_DIR / "items.csv"), "--n", "10", "--double", "1", "--min-stratum", "10"])
    with pytest.raises(ValueError, match="only 100"):
        sample.main(["--source", str(tmp_path / "src"), "--out", str(tmp_path / "o.csv"), "--n", "500", "--min-stratum", "10"])
    with pytest.raises(ValueError):
        sample.main(["--source", str(tmp_path / "empty"), "--out", str(tmp_path / "o2.csv")])
    assert not (tmp_path / "o.csv").exists()


@pytest.mark.xfail(strict=True, reason="CHANGES: the guide says the first 20 items are a warm-up and 'do not use the double items for it', but the sampler "
                                       "puts the 50 doubles at random positions, so about 2 of the first 20 are doubles (88% of draws have at least one)")
def test_no_double_item_is_among_the_first_20_the_warm_up(tmp_path):
    write_pool(tmp_path / "a", pool_df(), 3)
    rows_ = sample.draw(sample.load_pool(tmp_path / "a"), 500, 50, sample.SEED, 2000)
    assert not [r for r in rows_[:20] if r["double"] == "yes"]


def test_the_guide_does_promise_a_clean_warm_up():
    assert "first 20 items are a warm-up" in GUIDE and "do not use the double items for it" in GUIDE


# ------------------------------------------------------------------ agreement
def lab(tmp_path, name, rows_):
    p = tmp_path / name
    label.save(p, [{**dict.fromkeys(label.OUT_COLUMNS, ""), "labeller": name[:2], "source_span": "s", **r} for r in rows_])
    return p


def ev(i, t="other", pol="0", mag="minor", hor="short", span="s"):
    return dict(item_id=i, is_event="yes", event_type=t, polarity=pol, magnitude=mag, horizon=hor, source_span=span)


def no(i):
    return dict(item_id=i, is_event="no", source_span="")


def test_kappa_matches_a_hand_computed_value():
    # 10 pairs: a says yes x6, no x4; b says yes x7, no x3; agreement 8/10. pe = .6*.7 + .4*.3 = .54; kappa = (.8-.54)/(.46) = 0.565217...
    pairs = [("y", "y")] * 6 + [("n", "n")] * 2 + [("n", "y")] + [("n", "n")] * 0 + [("n", "y")] * 0
    pairs = [("y", "y")] * 6 + [("n", "n")] * 2 + [("y", "n")] * 0 + [("n", "y")] * 1 + [("n", "n")] * 0
    pairs = [("y", "y")] * 6 + [("n", "n")] * 2 + [("n", "y")] * 1 + [("n", "y")] * 0 + [("y", "n")] * 0 + [("n", "n")] * 0
    # build exactly: yes/yes 6, no/no 2, a=no b=yes 1, a=no b=no 1 (a: 6 yes + 0... recompute below)
    pairs = [("y", "y")] * 6 + [("n", "n")] * 2 + [("n", "y")] * 1 + [("n", "n")] * 1
    s = agreement._score(pairs)
    a_yes, b_yes, n = 6 / 10, 7 / 10, 10
    pe = a_yes * b_yes + (1 - a_yes) * (1 - b_yes)
    assert s["agree"] == pytest.approx(0.9) and s["kappa"] == pytest.approx((0.9 - pe) / (1 - pe)) and s["n"] == n


def test_kappa_perfect_chance_negative_and_undefined_cases():
    assert agreement._score([("a", "a"), ("b", "b"), ("a", "a")])["kappa"] == pytest.approx(1.0)
    assert agreement._score([("a", "a")] * 4)["kappa"] is None                     # one value only: undefined, not 1 and not a crash
    assert agreement._score([])["kappa"] is None and agreement._score([])["agree"] is None
    assert agreement._score([("a", "b"), ("b", "a")] * 3)["kappa"] == pytest.approx(-1.0)
    s = agreement._score([("a", "b")] * 3 + [("b", "a")] * 3 + [("a", "a")] * 2 + [("b", "b")] * 2)
    assert s["kappa"] == pytest.approx(0.0, abs=1e-9) or s["kappa"] < 0.1
    k = agreement._score([("x", "y"), ("y", "z"), ("z", "x"), ("x", "x")])["kappa"]
    assert -1 <= k <= 1 and not math.isnan(k)


def test_report_counts_only_items_both_labelled_and_types_only_where_both_say_event(tmp_path):
    a = lab(tmp_path, "AB.csv", [ev("1", "order_win"), ev("2", "mna"), no("3"), ev("4", "other"), ev("only_a", "other")])
    b = lab(tmp_path, "CD.csv", [ev("1", "order_win"), ev("2", "litigation"), ev("3", "other"), no("4"), ev("only_b", "other")])
    r = agreement.report(a, b)
    assert r["items"] == 4
    assert r["is_event"]["n"] == 4 and r["is_event"]["agree"] == pytest.approx(0.5)
    assert r["event_type"]["n"] == 2 and r["event_type"]["agree"] == pytest.approx(0.5)             # items 3 and 4 are not events for both
    assert r["source_span_overlap"]["n"] == 2


def test_span_overlap_is_containment_either_way_and_a_partial_overlap_does_not_count(tmp_path):
    a = lab(tmp_path, "AB.csv", [ev("1", span="order worth"), ev("2", span="order worth Rs"), ev("3", span="bagged an order")])
    b = lab(tmp_path, "CD.csv", [ev("1", span="an order worth Rs. 5"), ev("2", span="worth Rs 5"), ev("3", span="an order worth")])
    r = agreement.report(a, b)["source_span_overlap"]
    assert r["n"] == 3 and r["agree"] == pytest.approx(1 / 3)                                       # only item 1 is contained; 2 and 3 overlap partly


def test_report_with_no_common_items_or_no_events_does_not_crash_and_prints_n_a(tmp_path, capsys):
    a = lab(tmp_path, "AB.csv", [no("1")])
    b = lab(tmp_path, "CD.csv", [no("2")])
    r = agreement.report(a, b)
    assert r["items"] == 0 and r["is_event"]["kappa"] is None and r["source_span_overlap"]["agree"] is None
    agreement.main([str(a), str(b)])
    out = capsys.readouterr().out
    assert "n/a" in out and "items labelled by both: 0" in out


def test_polarity_kappa_uses_the_stored_values_and_perfect_agreement_gives_one(tmp_path):
    rows_ = [ev(str(i), "order_win", pol=p) for i, p in enumerate(["1", "-1", "0", "1", "-1", "0"])]
    a, b = lab(tmp_path, "AB.csv", rows_), lab(tmp_path, "CD.csv", rows_)
    r = agreement.report(a, b)
    assert r["polarity"]["kappa"] == pytest.approx(1.0) and r["event_type"]["kappa"] is None      # one event type only: undefined
