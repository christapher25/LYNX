"""L3: the QLoRA pipeline on a tiny random model and synthetic items. No download, no GPU, nothing under data/."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pandas as pd
import pytest
import torch

import config
from llm import gates, train_qlora as tq
from llm.extract import SymbolMaster
from scripts import llm_train as job

FIX = Path(__file__).parent / "fixtures" / "llm"
COMPANIES = [("ALPHA", "INE000A01010", "Alpha Industries Limited"), ("BETAPH", "INE000B01011", "Beta Pharma Limited"),
             ("GAMMAMOT", "INE000C01012", "Gamma Motors Limited"), ("DELTAFD", "INE000D01013", "Delta Foods Limited"), ("OMEGAST", "INE000E01014", "Omega Steel Limited")]
KINDS = [("{n} has received an order worth Rs {k} crore.", "order_win", "1", "material", "received an order worth Rs {k} crore"),
         ("{n} has informed the Exchange regarding Imposition of monetary penalty by the regulator.", "regulatory_action", "-1", "minor", "Imposition of monetary penalty"),
         ("{n} has informed the Exchange regarding Resignation of Mr Rao as Chief Financial Officer.", "management_change", "-1", "material", "Resignation of Mr Rao"),
         ("{n} has informed the Exchange regarding the Trading Window closure.", None, "", "", "")]
LAB_COLS = ["item_id", "is_event", "event_type", "polarity", "magnitude", "horizon", "source_span"]


def make_data(tmp, n_train=36, n_tune=6, n_test=4):
    """Synthetic assignment, labels (train+tune only), items (train+tune only) and a separate test labels file."""
    assign, labels, items, test_labels = [], [], [], []
    k = 0
    for split, count in (("train", n_train), ("tune", n_tune), ("test", n_test)):
        for _ in range(count):
            sym, isin, name = COMPANIES[k % 5]
            tmpl, et, pol, mag, span = KINDS[k % 4]
            text = tmpl.format(n=name, k=10 + k)
            iid = f"{split[0]}{k:03d}"
            row = {"item_id": iid, "is_event": "yes" if et else "no", "event_type": et or "", "polarity": pol, "magnitude": mag,
                   "horizon": "short" if et else "", "source_span": span.format(k=10 + k) if et else ""}
            assign.append({"item_id": iid, "split": split})
            if split == "test":
                test_labels.append(row)
            else:
                labels.append(row)
                items.append({"item_id": iid, "symbol": sym, "isin": isin, "text": text})
            k += 1
    def w(name, cols, rows):
        with open(tmp / name, "w", newline="", encoding="utf-8") as fh:
            wr = csv.DictWriter(fh, fieldnames=cols)
            wr.writeheader()
            wr.writerows(rows)
        return tmp / name
    return {"assignment": w("assignment.csv", ["item_id", "split"], assign), "labels": w("labels_trainval.csv", LAB_COLS, labels),
            "items": w("items_trainval.csv", ["item_id", "symbol", "isin", "text"], items), "test_labels": w("labels_holdout_test.csv", LAB_COLS, test_labels),
            "symbol_master": FIX / "symbol_master.csv"}


@pytest.fixture()
def data(tmp_path):
    return make_data(tmp_path)


@pytest.fixture(scope="module")
def master():
    return SymbolMaster(pd.read_csv(FIX / "symbol_master.csv", dtype=str))


def train_rows(data):
    a = tq.load_assignment(data["assignment"])
    return [r for r in tq.load_labelled(a, data["labels"], data["items"], {"train", "tune"}) if a[r["item_id"]] == "train"]


def args_for(data, out, *extra):
    return ["--assignment", str(data["assignment"]), "--labels", str(data["labels"]), "--items", str(data["items"]), "--symbol-master", str(data["symbol_master"]),
            "--out-root", str(out), "--smoke", *extra]


def run(data, out, *extra, **kw):
    kw.setdefault("gate_fn", lambda **k: None)
    kw.setdefault("mlflow_uri", (out / "mlruns").as_uri())
    return job.main(args_for(data, out, *extra), **kw)


# ----------------------------------------------------------------------------------------------------------------- O-3
def test_the_training_values_are_exactly_the_preregistered_ones():
    c = tq.CONFIG
    assert (c.quant_type, c.double_quant) == ("nf4", True)
    assert (c.lora_r, c.lora_alpha, c.lora_dropout) == (8, 16, 0.05)
    assert set(c.target_modules) == {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
    assert (c.learning_rate, c.lr_schedule, c.warmup_fraction, c.epochs) == (2e-4, "cosine", 0.03, 3)
    assert (c.micro_batch, c.grad_accum, c.effective_batch) == (1, 16, 16)
    assert (c.max_seq, c.gradient_checkpointing, c.seed, c.thinking) == (512, True, 0, False)
    with pytest.raises(Exception):
        c.lora_r = 16                                                                              # frozen


def test_the_prereg_document_states_the_same_numbers():
    text = (Path(config.PROJECT_ROOT) / "docs" / "llm" / "LLM_PREREG.md").read_text(encoding="utf-8")
    for needle in ("**r 8**", "alpha 16", "dropout 0.05", "learning rate 2e-4", "3% warm-up", "3 epochs", "effective batch 16", "**maximum sequence 512**", "seed 0"):
        assert needle in text, needle


def test_no_command_line_flag_changes_a_training_value():
    src = Path(job.__file__).read_text(encoding="utf-8")
    for bad in ("--lr", "--rank", "--lora", "--epochs", "--batch", "--seq", "--seed", "--dropout", "--alpha"):
        assert bad not in src.split("def main")[1].split("args = ap.parse_args")[0], bad


def test_max_steps_and_checkpoint_every_are_refused_without_smoke(data, tmp_path):
    a = args_for(data, tmp_path / "o")
    a.remove("--smoke")
    assert job.main(a + ["--max-steps", "2"], gate_fn=lambda **k: None) == job.EXIT_REFUSED
    assert job.main(a + ["--checkpoint-every", "2"], gate_fn=lambda **k: None) == job.EXIT_REFUSED


def test_a_real_run_needs_a_pinned_revision(data, tmp_path, capsys, monkeypatch):
    a = args_for(data, tmp_path / "o")
    a.remove("--smoke")
    monkeypatch.setattr(config, "LLM_MODEL_REVISION", None)
    assert job.main(a, gate_fn=lambda **k: None, mlflow_uri=(tmp_path / "m").as_uri()) == job.EXIT_REFUSED
    assert "not pinned" in capsys.readouterr().err


# ----------------------------------------------------------------------------------------------------------------- data
def test_a_test_named_file_is_refused(data, tmp_path):
    a = tq.load_assignment(data["assignment"])
    with pytest.raises(tq.TrainRefused, match="test file"):
        tq.load_labelled(a, data["test_labels"], data["items"], {"train", "tune"})
    for name in ("labels_test.csv", "test_labels.csv", "x-test.csv", "TEST.csv"):
        with pytest.raises(tq.TrainRefused):
            tq.refuse_test_path(tmp_path / name)
    tq.refuse_test_path(tmp_path / "latest_labels.csv")
    tq.refuse_test_path(tmp_path / "contest.csv")


def test_a_labels_file_holding_a_test_row_is_refused_whatever_its_name(data, tmp_path):
    rows = list(csv.DictReader(open(data["labels"], newline=""))) + list(csv.DictReader(open(data["test_labels"], newline="")))[:1]
    mixed = tmp_path / "labels_all.csv"
    with open(mixed, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LAB_COLS)
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(tq.TrainRefused, match="locked test|not in the assignment"):
        tq.load_labelled(tq.load_assignment(data["assignment"]), mixed, data["items"], {"train", "tune"})


def test_a_row_marked_test_in_the_assignment_is_refused_even_when_listed_as_train_elsewhere(data, tmp_path):
    a = tq.load_assignment(data["assignment"])
    a["t000"] = "test"
    with pytest.raises(tq.TrainRefused, match="locked test"):
        tq.load_labelled(a, data["labels"], data["items"], {"train", "tune"})
    with pytest.raises(tq.TrainRefused, match="not one of"):
        tq.load_labelled(tq.load_assignment(data["assignment"]), data["labels"], data["items"], {"train"})           # tune rows in a train-only read


def test_the_job_refuses_a_test_labels_file_and_never_trains(data, tmp_path):
    bad = dict(data, labels=data["test_labels"])
    assert run(bad, tmp_path / "o") == job.EXIT_REFUSED and not (tmp_path / "o").exists()


def test_the_assignment_is_checked(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("item_id,split\na,train\na,tune\n")
    with pytest.raises(tq.TrainRefused, match="duplicate"):
        tq.load_assignment(p)
    p.write_text("item_id,split\na,val\n")
    with pytest.raises(tq.TrainRefused, match="unknown split"):
        tq.load_assignment(p)


def test_loss_is_taken_on_the_answer_tokens_only(data, master):
    tok = tq.HashWordTokenizer()
    rows = train_rows(data)
    ex, stats = tq.build_examples(rows, master, tok, "A")
    assert stats["kept"] == len(rows) and not stats["dropped"]
    for e in ex:
        n_prompt = sum(1 for l in e["labels"] if l == tq.IGNORE)
        assert n_prompt > 100 and e["labels"][n_prompt:] == e["ids"][n_prompt:]                  # answer tokens are the labels, the rest is ignored
        assert e["labels"][-1] == tok.eos_id and len(e["ids"]) <= tq.CONFIG.max_seq


def test_the_answer_is_on_schema_masked_and_the_span_lies_in_the_shown_text(data, master):
    rows = train_rows(data)
    for r in rows:
        from llm import masking
        m = masking.mask(r["text"], master.own_names(r["symbol"], r["isin"]), master.other_names(r["symbol"], r["text"]))
        answer, why = tq.gold_answer(r, m, m.text)
        assert answer is not None, why
        obj = json.loads(answer)
        assert not obj["is_event"] or obj["source_span"] in m.text
        for _, _, _, _, name in [(0, 0, 0, 0, c[2]) for c in COMPANIES]:
            assert name not in answer


def test_a_gold_span_in_the_cut_off_part_drops_the_example_and_is_counted(master):
    filler = " ".join(f"filler{i}" for i in range(400))
    text = f"Alpha Industries Limited notice {filler} received an order worth Rs 5 crore"
    row = {"item_id": "x", "symbol": "ALPHA", "isin": "INE000A01010", "text": text, "is_event": "yes", "event_type": "order_win", "polarity": "1",
           "magnitude": "material", "horizon": "short", "source_span": "received an order worth Rs 5 crore"}
    ex, stats = tq.build_examples([row], master, tq.HashWordTokenizer(), "A")
    assert ex == [] and stats["dropped"] == {"gold span is in the cut-off part": 1}
    short = dict(row, text="Alpha Industries Limited notice received an order worth Rs 5 crore")
    ex, stats = tq.build_examples([short], master, tq.HashWordTokenizer(), "A")
    assert len(ex) == 1 and not ex[0]["truncated"]


def test_truncation_respects_the_512_budget_and_the_flag(master):
    filler = " ".join(f"word{i}" for i in range(600))
    row = {"item_id": "x", "symbol": "ALPHA", "isin": "INE000A01010", "text": f"Alpha Industries Limited received an order worth Rs 5 crore. {filler}",
           "is_event": "yes", "event_type": "order_win", "polarity": "1", "magnitude": "material", "horizon": "short", "source_span": "received an order worth Rs 5 crore"}
    ex, stats = tq.build_examples([row], master, tq.HashWordTokenizer(), "A")
    assert len(ex) == 1 and ex[0]["truncated"] is True and len(ex[0]["ids"]) <= 512 and stats["truncated_share"] == 1.0


# ----------------------------------------------------------------------------------------------------------------- smoke run
def adapter_state(folder):
    from safetensors.torch import load_file
    return load_file(str(folder / "adapter" / "adapter_model.safetensors"))


def only(out):
    return sorted(Path(out).iterdir())


def folders(out):
    return [p for p in only(out) if p.name.startswith("train_")]


def test_a_smoke_run_trains_logs_and_writes_a_complete_manifest(data, tmp_path):
    out = tmp_path / "o"
    assert run(data, out, "--checkpoint-every", "1", log_every=1) == 0
    (folder,) = folders(out)
    m = json.loads((folder / "manifest.json").read_text())
    for k in ("adapter_sha256", "base_model", "base_model_revision", "assignment_sha256", "labels_sha256", "items_sha256", "code_commit", "config_hash", "template",
              "train_examples", "tune_examples", "steps", "total_steps", "resource_triggers"):
        assert k in m, k
    assert m["adapter_sha256"] == tq.sha256_file(folder / "adapter" / "adapter_model.safetensors") and len(m["adapter_sha256"]) == 64
    assert m["assignment_sha256"] == tq.sha256_file(data["assignment"]) and m["smoke"] is True
    assert m["steps"] == m["total_steps"] == 9 and m["final_tune_loss"] < 1e9
    hist = [json.loads(l) for l in (folder / "metrics.jsonl").read_text().splitlines()]
    assert len(hist) == 9 and all(k in hist[0] for k in ("train_loss", "lr", "tokens_per_s", "peak_vram_gb", "tune_loss", "step"))
    assert hist[0]["peak_vram_gb"] is None or hist[0]["peak_vram_gb"] >= 0
    assert (folder / "train.log").read_text().count("train_loss") == 9
    rt = m["resource_triggers"]
    assert rt["trigger2_projected_hours"] is not None and "cpu" in rt["measured_on"] and rt["trigger1_fits_3_2_gb"] is None


def test_training_reduces_the_loss_on_the_tiny_set(data, tmp_path):
    out = tmp_path / "o"
    run(data, out)
    m = json.loads((folders(out)[0] / "manifest.json").read_text())
    assert m["final_tune_loss"] is not None and m["train_examples"]["kept"] == 36
    hist = [json.loads(l) for l in (folders(out)[0] / "metrics.jsonl").read_text().splitlines()]
    assert hist[-1]["train_loss"] < hist[0]["train_loss"]


def test_the_learning_rate_follows_warmup_then_cosine():
    model = torch.nn.Linear(2, 2)
    opt = torch.optim.AdamW(model.parameters(), lr=tq.CONFIG.learning_rate)
    sched = tq.make_schedule(opt, 100)
    lrs = []
    for _ in range(100):
        lrs.append(sched.get_last_lr()[0])
        opt.step()
        sched.step()
    assert lrs[0] == 0.0 and lrs[3] == pytest.approx(2e-4) and lrs[50] < lrs[10] and lrs[-1] < 1e-5          # 3% of 100 = 3 warm-up steps


class _Kill(BaseException):
    pass


def test_resume_after_a_kill_reproduces_the_uninterrupted_run(data, tmp_path):
    clean = tmp_path / "clean"
    assert run(data, clean, "--checkpoint-every", "1") == 0
    ref = adapter_state(folders(clean)[0])
    ref_sha = json.loads((folders(clean)[0] / "manifest.json").read_text())["adapter_sha256"]
    killed = tmp_path / "killed"

    def die(step):
        if step == 4:
            raise _Kill()
    with pytest.raises(_Kill):
        run(data, killed, "--checkpoint-every", "1", on_step=die)
    (folder,) = folders(killed)
    assert not (folder / "manifest.json").exists() and (folder / "checkpoint.pt").exists()
    assert job.main(["--resume", str(folder), "--smoke", "--checkpoint-every", "1"], gate_fn=lambda **k: None, mlflow_uri=(killed / "mlruns").as_uri()) == 0
    got = adapter_state(folder)
    assert set(got) == set(ref) and all(torch.equal(got[k], ref[k]) for k in ref)
    assert json.loads((folder / "manifest.json").read_text())["adapter_sha256"] == ref_sha
    assert len(folders(killed)) == 1


def test_resume_without_the_rng_state_would_differ(data, tmp_path, monkeypatch):
    clean = tmp_path / "clean"
    run(data, clean, "--checkpoint-every", "1")
    ref = adapter_state(folders(clean)[0])
    killed = tmp_path / "killed"

    def die(step):
        if step == 4:
            raise _Kill()
    with pytest.raises(_Kill):
        run(data, killed, "--checkpoint-every", "1", on_step=die)
    monkeypatch.setattr(tq, "_set_rng", lambda st: torch.manual_seed(12345))
    job.main(["--resume", str(folders(killed)[0]), "--smoke", "--checkpoint-every", "1"], gate_fn=lambda **k: None, mlflow_uri=(killed / "mlruns").as_uri())
    got = adapter_state(folders(killed)[0])
    assert not all(torch.equal(got[k], ref[k]) for k in ref)                                         # the equivalence test above really depends on the RNG state


def test_resume_refuses_a_changed_input(data, tmp_path):
    out = tmp_path / "o"

    def die(step):
        raise _Kill()
    with pytest.raises(_Kill):
        run(data, out, "--checkpoint-every", "1", on_step=die)
    data["items"].write_text(data["items"].read_text() + "x999,ALPHA,INE000A01010,extra\n")
    assert job.main(["--resume", str(folders(out)[0]), "--smoke"], gate_fn=lambda **k: None, mlflow_uri=(out / "mlruns").as_uri()) == job.EXIT_REFUSED


def test_a_second_run_never_overwrites_the_first(data, tmp_path):
    from datetime import datetime, timezone
    out = tmp_path / "o"
    clock = lambda: datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)      # noqa: E731
    run(data, out, clock=clock)
    before = {p.name: p.read_bytes() for p in folders(out)[0].iterdir() if p.is_file()}
    with pytest.raises(FileExistsError):
        run(data, out, clock=clock)
    assert {p.name: p.read_bytes() for p in folders(out)[0].iterdir() if p.is_file()} == before


def test_mlflow_missing_refuses_before_anything_is_written(data, tmp_path, capsys):
    def missing():
        raise tq.TrainRefused("mlflow is not importable; LEAD installs the owner-approved pin")
    assert run(data, tmp_path / "o", import_mlflow=missing) == job.EXIT_REFUSED
    assert "mlflow" in capsys.readouterr().err and not (tmp_path / "o").exists()


def test_the_mlflow_store_receives_params_and_metrics(data, tmp_path):
    import mlflow
    out = tmp_path / "o"
    run(data, out, "--max-steps", "3", log_every=1)
    mlflow.set_tracking_uri((out / "mlruns").as_uri())
    runs = mlflow.search_runs(experiment_names=["llm_qlora"])
    assert len(runs) == 1 and runs.iloc[0]["params.lora_r"] == "8" and runs.iloc[0]["params.learning_rate"] == "0.0002"
    assert len(runs.iloc[0]["params.sha256_assignment"]) == 64


def test_nothing_is_written_outside_the_run_folder_and_the_mlflow_store(data, tmp_path):
    out = tmp_path / "o"
    before = {p for p in tmp_path.rglob("*")}
    run(data, out)
    created = {p for p in tmp_path.rglob("*")} - before
    allowed = (out,)
    assert created and all(any(a == p or a in p.parents for a in allowed) for p in created)


def test_the_gates_refuse_and_the_own_jobs_are_ignored(data, tmp_path, capsys, monkeypatch):
    def refuse(**kw):
        raise gates.GateRefused("another job is running: prism_train")
    assert run(data, tmp_path / "o", gate_fn=refuse) == job.EXIT_REFUSED and not (tmp_path / "o").exists()
    from scripts import run_job
    monkeypatch.setattr(run_job, "load_jobs", lambda: {"llm_train": {}, "llm_extract": {}, "prism_train": {}})
    monkeypatch.setattr(run_job, "refresh", lambda n: {"state": "running"})
    assert gates.running_jobs(ignore=job.OWN_JOBS) == ["prism_train"]


def test_resource_triggers_are_recorded_and_never_switch_the_model():
    r = tq.resource_triggers({"peak_vram_gb": 3.5, "seconds_per_step": 100.0, "total_steps": 1000})
    assert r["trigger1_fits_3_2_gb"] is False and r["trigger2_projected_hours"] == pytest.approx(100000 / 3600) and r["trigger2_over_12h"] is True
    assert tq.resource_triggers({"peak_vram_gb": 2.9, "seconds_per_step": 1.0, "total_steps": 1000})["trigger1_fits_3_2_gb"] is True
    assert "LEAD" in r["note"]


def test_config_gets_the_mlflow_uri_and_the_code_never_names_the_labeling_folder():
    assert config.LLM_MLFLOW_URI.startswith("file:") and "labeling" not in config.LLM_MLFLOW_URI
    for f in (Path(tq.__file__), Path(job.__file__)):
        src = f.read_text(encoding="utf-8")
        assert "LABELING_DIR" not in src and "data/labeling" not in src, f.name


# ----------------------------------------------------------------------------------------------------------------- TESTER round 1 (L3-test.md)
def test_the_lora_initialisation_does_not_depend_on_what_ran_before_it():
    def adapter(prelude):
        model = tq.tiny_model(seed=0)
        for _ in range(prelude):
            torch.rand(7)                                           # stands in for the random draws of loading a 4-bit model
        peft = tq.add_lora(model)
        return {k: v.clone() for k, v in peft.state_dict().items() if "lora_A" in k}
    a, b = adapter(0), adapter(5)
    assert all(torch.equal(a[k], b[k]) for k in a)


def test_a_duplicate_label_id_is_refused(data, tmp_path):
    rows = list(csv.DictReader(open(data["labels"], newline="")))
    dup = tmp_path / "labels_dup.csv"
    with open(dup, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LAB_COLS)
        w.writeheader()
        w.writerows(rows + [rows[0]])
    with pytest.raises(tq.TrainRefused, match="duplicate"):
        tq.load_labelled(tq.load_assignment(data["assignment"]), dup, data["items"], {"train", "tune"})


def test_run_json_records_the_base_model_and_resume_refuses_another(data, tmp_path):
    out = tmp_path / "o"

    def die(step):
        raise _Kill()
    with pytest.raises(_Kill):
        run(data, out, "--checkpoint-every", "1", on_step=die)
    folder = folders(out)[0]
    meta = json.loads((folder / "run.json").read_text())
    assert meta["model"] == {"id": "tiny-random-qwen3", "revision": None}
    meta["model"] = {"id": "Qwen/Qwen3-4B", "revision": "abc"}
    (folder / "run.json").write_text(json.dumps(meta))
    assert job.main(["--resume", str(folder), "--smoke"], gate_fn=lambda **k: None, mlflow_uri=(out / "mlruns").as_uri()) == job.EXIT_REFUSED


@pytest.mark.parametrize("flag", ["--max-steps", "--checkpoint-every"])
def test_a_zero_or_negative_cap_is_refused_not_read_as_no_cap(data, tmp_path, flag, capsys):
    for v in ("0", "-1"):
        assert run(data, tmp_path / "o", flag, v) == job.EXIT_REFUSED and not (tmp_path / "o").exists()
    with pytest.raises(tq.TrainRefused):
        tq.train(None, [], [], tmp_path, max_steps=0)


def test_the_labeling_scan_of_l1_does_not_trip_over_this_modules_names():
    src = Path(tq.__file__).read_text(encoding="utf-8")
    assert "labels_" not in src and "LABELING_DIR" not in src and "data/labeling" not in src
