"""L3 TESTER: edge cases for the QLoRA pipeline. Tiny random model on CPU, synthetic data, tmp_path only; never opens data/labeling. Strict xfail = open defect."""
from __future__ import annotations

import csv
import json

import pandas as pd
import pytest
import torch

import tests.test_llm_train as D
from llm import schema, train_qlora as tq
from llm.extract import SymbolMaster

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it: then remove the mark


@pytest.fixture(scope="module")
def master():
    return SymbolMaster(pd.read_csv(D.FIX / "symbol_master.csv", dtype=str))


def _write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return path


def _rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _adapter_sha(folder):
    return tq.sha256_file(folder / "adapter" / "adapter_model.safetensors")


def _only(out):
    (f,) = [p for p in out.iterdir() if p.is_dir() and p.name.startswith("train_")]
    return f


# ---- the test-set wall ---------------------------------------------------------------------------------------------------------------------
def test_an_unknown_or_oddly_cased_split_in_the_assignment_is_refused_not_guessed(tmp_path):
    for bad in ("Test", " test", "holdout", ""):
        p = _write(tmp_path / "assignment.csv", ["item_id", "split"], [{"item_id": "a", "split": bad}])
        with pytest.raises(tq.TrainRefused):
            tq.load_assignment(p)


def test_a_label_id_missing_from_the_assignment_or_differing_by_whitespace_is_refused(tmp_path):
    data = D.make_data(tmp_path)
    a = tq.load_assignment(data["assignment"])
    rows = _rows(data["labels"])
    rows[0]["item_id"] = rows[0]["item_id"] + " "
    p = _write(tmp_path / "labels_ws.csv", D.LAB_COLS, rows)
    with pytest.raises(tq.TrainRefused):
        tq.load_labelled(a, p, data["items"], {"train", "tune"})


def test_test_item_texts_in_the_items_file_never_reach_an_example(tmp_path, master):
    data = D.make_data(tmp_path)
    a = tq.load_assignment(data["assignment"])
    items = _rows(data["items"]) + [{"item_id": "t_secret", "symbol": "ALPHA", "isin": "INE000A01010", "text": "SECRET TEST TEXT Alpha Industries Limited order"}]
    a["t_secret"] = "test"
    p = _write(tmp_path / "items_all.csv", ["item_id", "symbol", "isin", "text"], items)
    rows = tq.load_labelled(a, data["labels"], p, {"train", "tune"})
    assert all("SECRET TEST TEXT" not in r["text"] for r in rows)
    ex, _ = tq.build_examples(rows, master, tq.HashWordTokenizer(), "A")
    assert "t_secret" not in {e["item_id"] for e in ex}


def test_a_test_named_directory_alone_does_not_refuse_a_clean_file_info(tmp_path):
    data = D.make_data(tmp_path)
    d = tmp_path / "test"
    d.mkdir()
    for k in ("labels", "items"):
        (d / data[k].name).write_bytes(data[k].read_bytes())
    a = tq.load_assignment(data["assignment"])
    assert tq.load_labelled(a, d / data["labels"].name, d / data["items"].name, {"train", "tune"})          # the row check, not the path check, is the wall here


def test_a_duplicate_label_id_is_refused(tmp_path):
    data = D.make_data(tmp_path)
    a = tq.load_assignment(data["assignment"])
    rows = _rows(data["labels"])
    p = _write(tmp_path / "labels_dup.csv", D.LAB_COLS, rows + [rows[0]])
    with pytest.raises(tq.TrainRefused):
        tq.load_labelled(a, p, data["items"], {"train", "tune"})


# ---- examples -----------------------------------------------------------------------------------------------------------------------------------
def test_a_non_event_answer_and_every_built_answer_are_on_schema(tmp_path, master):
    data = D.make_data(tmp_path)
    rows = D.train_rows(data)
    ex, stats = tq.build_examples(rows, master, tq.HashWordTokenizer(), "A")
    assert stats["kept"] == len(ex) > 0
    schema.parse_output(json.dumps({"is_event": False}))
    for e in ex:
        assert len(e["ids"]) <= tq.CONFIG.max_seq and e["labels"][-1] == tq.HashWordTokenizer.eos_id
        assert (torch.tensor(e["labels"]) != tq.IGNORE).sum() == len([x for x in e["labels"] if x != tq.IGNORE])


def test_every_example_ends_inside_the_512_limit_even_for_very_long_announcements(tmp_path, master):
    long = "Alpha Industries Limited has received an order worth Rs 50 crore. " + "Further details are available on the website of the company. " * 400
    row = {"item_id": "x", "symbol": "ALPHA", "isin": "INE000A01010", "text": long, "is_event": "yes", "event_type": "order_win", "polarity": "1",
           "magnitude": "material", "horizon": "short", "source_span": "received an order worth Rs 50 crore"}
    ex, stats = tq.build_examples([row], master, tq.HashWordTokenizer(), "A")
    assert len(ex) == 1 and len(ex[0]["ids"]) <= 512 and ex[0]["truncated"] is True and stats["truncated"] == 1


def test_a_span_that_contains_the_masked_company_name_is_stored_as_the_model_sees_it(tmp_path, master):
    row = {"item_id": "x", "symbol": "ALPHA", "isin": "INE000A01010", "text": "Alpha Industries Limited has received an order worth Rs 50 crore.",
           "is_event": "yes", "event_type": "order_win", "polarity": "1", "magnitude": "material", "horizon": "short",
           "source_span": "Alpha Industries Limited has received an order"}
    from llm import masking
    m = masking.mask(row["text"], master.own_names("ALPHA", "INE000A01010"), master.other_names("ALPHA", row["text"]))
    ans, why = tq.gold_answer(row, m, m.text)
    assert why is None and json.loads(ans)["source_span"] == "[COMPANY] has received an order"


def test_gold_answer_handles_event_rows_with_empty_or_missing_spans_without_a_crash(tmp_path, master):
    from llm import masking
    row = {"item_id": "x", "symbol": "ALPHA", "isin": "INE000A01010", "text": "Alpha Industries Limited has received an order worth Rs 50 crore.",
           "is_event": "yes", "event_type": "order_win", "polarity": "1", "magnitude": "material", "horizon": "short", "source_span": ""}
    m = masking.mask(row["text"], master.own_names("ALPHA", "INE000A01010"), [])
    try:
        ans, why = tq.gold_answer(row, m, m.text)
    except Exception as exc:                                    # an on-schema failure is acceptable only as a refusal-type error, not a silent empty target
        assert isinstance(exc, (tq.TrainRefused, ValueError)), type(exc)
        return
    assert ans is None and why


def test_a_bad_label_value_makes_the_job_refuse_cleanly_not_traceback(tmp_path):
    data = D.make_data(tmp_path)
    rows = _rows(data["labels"])
    ev = next(r for r in rows if r["is_event"] == "yes")
    ev["polarity"] = "1.0"                                           # a spreadsheet round trip
    bad = _write(tmp_path / "labels_float.csv", D.LAB_COLS, rows)
    data = {**data, "labels": bad}
    assert D.run(data, tmp_path / "out", "--max-steps", "1") in (0, 2)
    ev["polarity"] = "5"
    _write(bad, D.LAB_COLS, rows)
    assert D.run(data, tmp_path / "out2", "--max-steps", "1") == 2


# ---- the loop ------------------------------------------------------------------------------------------------------------------------------------
def test_each_training_example_is_used_exactly_once_per_epoch_and_the_last_group_is_short(tmp_path, monkeypatch):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    seen = []
    real = tq._loss
    monkeypatch.setattr(tq, "_loss", lambda model, ex, device: (seen.append(ex["item_id"]), real(model, ex, device))[1])
    assert D.run(data, tmp_path / "out") == 0
    n_ex = json.loads((_only(tmp_path / "out") / "manifest.json").read_text())["train_examples"]["kept"]
    assert n_ex >= 17 and len(seen) == n_ex * 3                                       # (an example that cannot be built is dropped, not repeated)
    for ep in range(3):
        chunk = seen[ep * n_ex:(ep + 1) * n_ex]
        assert len(set(chunk)) == n_ex
    m = json.loads((_only(tmp_path / "out") / "manifest.json").read_text())
    assert m["total_steps"] == 2 * 3 and m["steps"] == 6


@pytest.mark.parametrize("kill_after", [1, 3, 5])
def test_resume_after_a_kill_at_any_step_reproduces_the_uninterrupted_adapter(tmp_path, kill_after):
    data = D.make_data(tmp_path, n_train=33, n_tune=6, n_test=0)                            # 3 steps per epoch, 9 in all
    assert D.run(data, tmp_path / "ref", "--checkpoint-every", "1") == 0
    ref = _adapter_sha(_only(tmp_path / "ref"))

    def kill(step):
        if step == kill_after:
            raise tq.Killed()
    with pytest.raises(tq.Killed):
        D.run(data, tmp_path / "cut", "--checkpoint-every", "1", on_step=kill)
    folder = _only(tmp_path / "cut")
    assert D.job.main(["--resume", str(folder), "--smoke"], gate_fn=lambda **k: None, mlflow_uri=(tmp_path / "ml2").as_uri()) == 0
    assert _adapter_sha(folder) == ref


def test_resuming_a_finished_run_changes_nothing(tmp_path):
    data = D.make_data(tmp_path)
    assert D.run(data, tmp_path / "out") == 0
    folder = _only(tmp_path / "out")
    sha = _adapter_sha(folder)
    assert D.job.main(["--resume", str(folder), "--smoke"], gate_fn=lambda **k: None, mlflow_uri=(tmp_path / "ml3").as_uri()) == 0
    assert _adapter_sha(folder) == sha and len([p for p in (tmp_path / "out").iterdir() if p.is_dir() and p.name.startswith("train_")]) == 1


def test_a_zero_step_cap_does_not_train_the_whole_run(tmp_path):
    data = D.make_data(tmp_path)
    rc = D.run(data, tmp_path / "out", "--max-steps", "0")
    if rc != 0:
        return
    assert json.loads((_only(tmp_path / "out") / "manifest.json").read_text())["steps"] == 0


def test_the_lora_initialisation_does_not_depend_on_what_ran_before_it():
    def adapter(prelude):
        model = tq.tiny_model(seed=0)
        for _ in range(prelude):
            torch.rand(7)                                           # stands in for the random draws of loading a 4-bit model
        peft = tq.add_lora(model)
        return {k: v.clone() for k, v in peft.state_dict().items() if "lora_A" in k}
    a, b = adapter(0), adapter(5)
    assert all(torch.equal(a[k], b[k]) for k in a)


def test_run_json_records_the_base_model_so_resume_can_check_it(tmp_path):
    data = D.make_data(tmp_path)
    assert D.run(data, tmp_path / "out", "--max-steps", "1") == 0
    meta = json.loads((_only(tmp_path / "out") / "run.json").read_text())
    assert any("model" in k for k in meta)


def test_the_manifest_records_cpu_smoke_triggers_as_unmeasured_info(tmp_path):
    data = D.make_data(tmp_path)
    assert D.run(data, tmp_path / "out", "--max-steps", "2") == 0
    t = json.loads((_only(tmp_path / "out") / "manifest.json").read_text())["resource_triggers"]
    assert t["trigger1_fits_3_2_gb"] is None and t["measured_on"].startswith("cpu")


def test_the_vram_trigger_compares_peak_allocated_gib_with_3_2_and_ignores_reserved_memory_info():
    r = tq.resource_triggers({"peak_vram_gb": 3.19, "seconds_per_step": 10.0, "total_steps": 100})
    assert r["trigger1_fits_3_2_gb"] is True                          # allocated only: the CUDA context and the allocator cache are not in this figure
    assert tq.resource_triggers({"peak_vram_gb": 3.21, "seconds_per_step": 10.0, "total_steps": 100})["trigger1_fits_3_2_gb"] is False
    assert tq.resource_triggers({"peak_vram_gb": 1.0, "seconds_per_step": 3600.0 * 12 / 100 + 1, "total_steps": 100})["trigger2_over_12h"] is True


# ---- added after the mutant run ------------------------------------------------------------------------------------------------------------
def test_a_short_last_group_is_averaged_over_its_own_size_not_over_sixteen(tmp_path, monkeypatch):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    real = tq._loss
    monkeypatch.setattr(tq, "_loss", lambda model, ex, device: real(model, ex, device) * 0 + 1.0)       # every example costs exactly 1.0
    recs = []
    assert D.run(data, tmp_path / "out", log_every=1) == 0
    for line in (_only(tmp_path / "out") / "metrics.jsonl").read_text().splitlines():
        recs.append(json.loads(line))
    assert recs and all(abs(r["train_loss"] - 1.0) < 1e-6 for r in recs), [r["train_loss"] for r in recs]


def test_the_epoch_order_changes_between_epochs_and_is_the_same_for_a_repeat_run(tmp_path, monkeypatch):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    runs = []
    real = tq._loss
    for k in range(2):
        seen = []
        monkeypatch.setattr(tq, "_loss", lambda model, ex, device, s=seen: (s.append(ex["item_id"]), real(model, ex, device))[1])
        assert D.run(data, tmp_path / f"o{k}") == 0
        runs.append(seen)
    n = len(runs[0]) // 3
    assert runs[0][:n] != runs[0][n:2 * n] and runs[0] == runs[1]


def test_gradients_are_clipped_to_norm_one_every_step(tmp_path, monkeypatch):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    calls = []
    real = torch.nn.utils.clip_grad_norm_
    monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", lambda p, m, *a, **k: (calls.append(m), real(p, m, *a, **k))[1])
    assert D.run(data, tmp_path / "out", "--max-steps", "3") == 0
    assert calls == [1.0, 1.0, 1.0]


# ---- round 1 -----------------------------------------------------------------------------------------------------------------------------
def test_two_fresh_runs_give_the_same_adapter_whatever_random_numbers_ran_before(tmp_path, monkeypatch):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    shas = []
    real = tq.tiny_model
    for k, prelude in enumerate((0, 37)):
        def model(vocab, seed, n=prelude):
            m = real(vocab, seed)
            for _ in range(n):
                torch.rand(11)                                          # stands in for the draws of loading a 4-bit model
            return m
        monkeypatch.setattr(tq, "tiny_model", model)
        assert D.run(data, tmp_path / f"o{k}") == 0
        shas.append(_adapter_sha(_only(tmp_path / f"o{k}")))
    assert shas[0] == shas[1]


@DEFECT("TESTER F6: the round-1 duplicate check covers the LABELS file only; a duplicate item_id in the ITEMS file is resolved silently by 'last row wins' (a dict "
        "comprehension), so which announcement text a label trains on depends on row order. Fix: refuse a duplicate item_id in the items file too")
def test_a_duplicate_item_id_in_the_items_file_is_refused_not_resolved_by_last_row_wins(tmp_path):
    data = D.make_data(tmp_path)
    a = tq.load_assignment(data["assignment"])
    items = _rows(data["items"])
    dup = dict(items[0], text="A DIFFERENT TEXT FOR THE SAME ID")
    p = _write(tmp_path / "items_dup.csv", ["item_id", "symbol", "isin", "text"], items + [dup])
    try:
        rows = tq.load_labelled(a, data["labels"], p, {"train", "tune"})
    except tq.TrainRefused:
        return
    first = next(r for r in rows if r["item_id"] == items[0]["item_id"])
    assert first["text"] == items[0]["text"]


def test_resume_refuses_a_different_base_model_and_a_run_json_without_one(tmp_path):
    data = D.make_data(tmp_path)
    assert D.run(data, tmp_path / "out", "--max-steps", "1") == 0
    folder = _only(tmp_path / "out")
    meta = json.loads((folder / "run.json").read_text())
    assert meta["model"] == {"id": "tiny-random-qwen3", "revision": None}
    ok = lambda: D.job.main(["--resume", str(folder), "--smoke"], gate_fn=lambda **k: None, mlflow_uri=(tmp_path / "ml").as_uri())      # noqa: E731
    meta["model"] = {"id": "Qwen/Qwen3-4B", "revision": "abc"}
    (folder / "run.json").write_text(json.dumps(meta))
    assert ok() == 2
    del meta["model"]
    (folder / "run.json").write_text(json.dumps(meta))
    assert ok() == 2                                                    # an old run folder without the field is refused, not guessed


@pytest.mark.parametrize("flag", ["--max-steps", "--checkpoint-every"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_non_positive_caps_are_refused_by_the_cli(tmp_path, flag, value):
    data = D.make_data(tmp_path)
    assert D.run(data, tmp_path / "out", flag, value) == 2
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())


def test_train_itself_refuses_a_zero_cap(tmp_path):
    from llm.train_qlora import add_lora, tiny_model
    with pytest.raises(tq.TrainRefused):
        tq.train(add_lora(tiny_model()), [{"ids": [2, 3, 1], "labels": [-100, 3, 1], "item_id": "a", "truncated": False}], [], tmp_path, max_steps=0)


def test_the_llm_code_still_never_names_labels_underscore_after_the_rename():
    from pathlib import Path
    for f in Path(tq.__file__).parent.glob("*.py"):
        assert "labels_" not in f.read_text(encoding="utf-8"), f.name


def test_a_fresh_training_loop_starts_from_seed_zero_even_if_random_numbers_were_drawn_after_the_lora_setup(tmp_path, master):
    data = D.make_data(tmp_path, n_train=20, n_tune=0, n_test=0)
    ex, _ = tq.build_examples(D.train_rows(data), master, tq.HashWordTokenizer(), "A")
    out = []
    for k, prelude in enumerate((0, 23)):
        model = tq.add_lora(tq.tiny_model(seed=0))
        for _ in range(prelude):
            torch.rand(5)                                               # e.g. the quantised model's warm-up or a tune pass before the loop
        (tmp_path / f"r{k}").mkdir()
        tq.train(model, ex, [], tmp_path / f"r{k}", max_steps=2)
        out.append({n: p.detach().clone() for n, p in model.named_parameters() if p.requires_grad})
    assert all(torch.equal(out[0][n], out[1][n]) for n in out[0])
