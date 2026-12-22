"""L3: QLoRA fine-tuning pipeline (LLM_PREREG section 1, O-3). Smoke-tested on a tiny random model only; the first real run is LEAD's.

Every training value is fixed in `TrainConfig` (no flag changes one). Smoke mode may only cap the number of steps and swap the model for a tiny random
one built in-process. Training reads train (and tune) labels only: a labels file named like a test file, or holding any id that the assignment file marks
`test` (or does not list), is refused. Loss is taken on the answer tokens only. Nothing is written outside the run folder (and the MLflow store)."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import random
import re
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

from llm import masking, prompt as prompt_mod
from llm.schema import POLARITY_INT, parse_output

IGNORE = -100
TRAIN_SPLITS, TUNE_SPLIT = ("train",), "tune"
_TESTISH = re.compile(r"(^|[_\-.])test([_\-.]|$)", re.IGNORECASE)


class TrainRefused(RuntimeError):
    pass


@dataclass(frozen=True)
class TrainConfig:
    """Exactly O-3 of LLM_PREREG. frozen: nothing assigns to it after construction."""
    quant_type: str = "nf4"
    double_quant: bool = True
    compute_dtype: str = "bf16-if-supported-else-fp16"
    lora_r: int = 8
    lora_alpha: int = 16
    lora_dropout: float = 0.05
    target_modules: tuple = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
    learning_rate: float = 2e-4
    lr_schedule: str = "cosine"
    warmup_fraction: float = 0.03
    epochs: int = 3
    micro_batch: int = 1
    grad_accum: int = 16
    max_seq: int = 512
    gradient_checkpointing: bool = True
    seed: int = 0
    thinking: bool = False

    @property
    def effective_batch(self) -> int:
        return self.micro_batch * self.grad_accum


CONFIG = TrainConfig()


def config_hash(cfg: TrainConfig, template_id: str) -> str:
    return hashlib.sha256(json.dumps({**asdict(cfg), "template": template_id}, sort_keys=True).encode()).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------------------------ tokenizer
class HashWordTokenizer:
    """The tiny stand-in for smoke tests: words and punctuation hashed into a small vocabulary. Deterministic across processes (crc32)."""
    vocab_size, pad_id, eos_id = 2048, 0, 1

    def encode(self, text: str) -> list[int]:
        return [2 + zlib.crc32(w.encode("utf-8")) % (self.vocab_size - 2) for w in re.findall(r"\w+|[^\w\s]", text)]

    encode_prompt = encode


class HFTokenizer:                                                         # pragma: no cover - not run in L3
    """The real tokenizer, with the chat template of L1's backend (thinking off), so training and extraction see the same prompt shape."""

    def __init__(self, tok):
        self.tok, self.pad_id, self.eos_id = tok, tok.pad_token_id, tok.eos_token_id

    def encode(self, text):
        return self.tok.encode(text, add_special_tokens=False)

    def encode_prompt(self, text):
        chat = self.tok.apply_chat_template([{"role": "user", "content": text}], tokenize=False, add_generation_prompt=True, enable_thinking=False)
        return self.tok.encode(chat, add_special_tokens=False)


# ------------------------------------------------------------------------------------------------------------------ data
def _read(path) -> list[dict]:
    csv.field_size_limit(10_000_000)
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def refuse_test_path(path) -> None:
    if _TESTISH.search(Path(path).name):
        raise TrainRefused(f"{Path(path).name}: a file named like a test file is never opened by training code")


def load_assignment(path) -> dict:
    rows = _read(path)
    out = {}
    for r in rows:
        if r["split"] not in {"train", "tune", "test"}:
            raise TrainRefused(f"assignment: unknown split {r['split']!r}")
        if r["item_id"] in out:
            raise TrainRefused(f"assignment: duplicate id {r['item_id']}")
        out[r["item_id"]] = r["split"]
    return out


def load_labelled(assignment: dict, label_file, items_path, splits) -> list[dict]:
    """The label rows of the requested splits, joined to their item rows. Refuses: a test-named file; any label id that is not assigned, or is
    assigned `test`, or is outside `splits` (the whole file is refused, not filtered, so a mixed file can never be used by accident)."""
    for p in (label_file, items_path):
        refuse_test_path(p)
    labels = _read(label_file)
    for r in labels:
        split = assignment.get(r["item_id"])
        if split is None:
            raise TrainRefused(f"label {r['item_id']}: not in the assignment file")
        if split == "test":
            raise TrainRefused(f"label {r['item_id']}: assigned to the locked test; training code never reads it")
        if split not in splits:
            raise TrainRefused(f"label {r['item_id']}: split {split} is not one of {sorted(splits)}")
    ids = [r["item_id"] for r in labels]
    if len(set(ids)) != len(ids):
        raise TrainRefused(f"label file: duplicate item_id {sorted({i for i in ids if ids.count(i) > 1})[:3]}")
    items = {r["item_id"]: r for r in _read(items_path) if assignment.get(r["item_id"]) not in (None, "test")}
    out = []
    for r in labels:
        if r["item_id"] not in items:
            raise TrainRefused(f"label {r['item_id']}: no item text")
        out.append({**items[r["item_id"]], **r})
    return out


def _original_to_masked(masked: masking.MaskedText, pos: int):
    shift = 0
    for m_start, m_end, o_start, o_end, token in masked.replacements:
        if o_end <= pos:
            shift += len(token) - (o_end - o_start)
        elif o_start < pos:
            return None                                                    # inside a replaced name
    return pos + shift


def gold_answer(row: dict, masked: masking.MaskedText, shown: str):
    """(answer JSON text, None) or (None, reason). The span is located in the ORIGINAL text, then read from the masked text the model will see; it must lie
    inside the part that survived truncation."""
    if row["is_event"] == "no":
        return json.dumps({"is_event": False}), None
    span = row["source_span"]
    start = masked.original.find(span)
    if start < 0:
        return None, "gold span not in the text"
    ms, me = _original_to_masked(masked, start), _original_to_masked(masked, start + len(span))
    if ms is None or me is None:
        return None, "gold span cuts a masked name"
    shown_span = masked.text[ms:me]
    if shown_span not in shown or masked.text.find(shown_span) + len(shown_span) > len(shown):
        return None, "gold span is in the cut-off part"
    pol = {v: k for k, v in POLARITY_INT.items()}[int(row["polarity"])]
    answer = {"is_event": True, "event_type": row["event_type"], "polarity": pol, "magnitude": row["magnitude"], "horizon": row["horizon"],
              "source_span": shown_span}
    text = json.dumps(answer)
    parse_output(text)                                                     # the training target is itself on-schema
    return text, None


def build_examples(rows, master, tok, template_id: str, cfg: TrainConfig = CONFIG):
    """(examples, stats). Example: ids, labels (-100 on the prompt), item_id, truncated. Rows that cannot be turned into a valid example are dropped
    with a reason and counted, never repaired."""
    count = lambda t: len(tok.encode_prompt(t))                            # noqa: E731
    examples, dropped, truncated = [], {}, 0
    for r in rows:
        sym, isin = r.get("symbol", ""), r.get("isin", "")
        m = masking.mask(r["text"], master.own_names(sym, isin), master.other_names(sym, r["text"]))
        try:
            p = prompt_mod.build_prompt(template_id, m.text, count, max_tokens=cfg.max_seq, answer_tokens=prompt_mod.TRAIN_ANSWER_TOKENS, chat_tokens=0)
        except prompt_mod.PromptRefused as exc:
            dropped[str(exc)] = dropped.get(str(exc), 0) + 1
            continue
        answer, why = gold_answer(r, m, p.announcement)
        if answer is None:
            dropped[why] = dropped.get(why, 0) + 1
            continue
        prompt_ids, answer_ids = tok.encode_prompt(p.text), tok.encode(answer) + [tok.eos_id]
        if len(prompt_ids) + len(answer_ids) > cfg.max_seq:
            dropped["longer than the sequence limit"] = dropped.get("longer than the sequence limit", 0) + 1
            continue
        truncated += p.truncated
        examples.append({"item_id": r["item_id"], "ids": prompt_ids + answer_ids, "labels": [IGNORE] * len(prompt_ids) + answer_ids, "truncated": p.truncated})
    return examples, {"kept": len(examples), "dropped": dropped, "truncated": truncated, "truncated_share": truncated / len(examples) if examples else None}


# ------------------------------------------------------------------------------------------------------------------ model
def tiny_model(vocab_size: int = HashWordTokenizer.vocab_size, seed: int = 0):
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM
    torch.manual_seed(seed)
    conf = Qwen3Config(vocab_size=vocab_size, hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2,
                       head_dim=8, max_position_embeddings=1024, tie_word_embeddings=False)
    return Qwen3ForCausalLM(conf)


def real_model(model_name, revision, weights_dir):                         # pragma: no cover - the real model is not loaded in L3
    if not revision:
        raise TrainRefused("LLM_MODEL_REVISION is not pinned; LEAD pins it at download, nothing trains for real before")
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    dtype = torch.bfloat16 if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else torch.float16
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type=CONFIG.quant_type, bnb_4bit_use_double_quant=CONFIG.double_quant, bnb_4bit_compute_dtype=dtype)
    kw = dict(revision=revision, cache_dir=str(weights_dir), local_files_only=True)
    tok = AutoTokenizer.from_pretrained(model_name, **kw)
    model = AutoModelForCausalLM.from_pretrained(model_name, quantization_config=quant, device_map="auto", **kw)
    from peft import prepare_model_for_kbit_training
    return prepare_model_for_kbit_training(model, use_gradient_checkpointing=True), HFTokenizer(tok)


def add_lora(model, cfg: TrainConfig = CONFIG):
    import torch
    from peft import LoraConfig, get_peft_model
    torch.manual_seed(cfg.seed)                                            # O-3 seed 0 on every path: the LoRA A matrices must not depend on what loaded before
    if cfg.gradient_checkpointing:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
    conf = LoraConfig(r=cfg.lora_r, lora_alpha=cfg.lora_alpha, lora_dropout=cfg.lora_dropout, target_modules=list(cfg.target_modules), task_type="CAUSAL_LM")
    return get_peft_model(model, conf)


# ------------------------------------------------------------------------------------------------------------------ loop
def steps_per_epoch(n_examples: int, cfg: TrainConfig = CONFIG) -> int:
    return math.ceil(n_examples / cfg.effective_batch)


def make_schedule(optimizer, total_steps: int, cfg: TrainConfig = CONFIG):
    from transformers import get_cosine_schedule_with_warmup
    return get_cosine_schedule_with_warmup(optimizer, math.ceil(cfg.warmup_fraction * total_steps), total_steps)


def _epoch_order(n: int, epoch: int, seed: int) -> list[int]:
    order = list(range(n))
    random.Random(seed * 1_000_003 + epoch).shuffle(order)               # independent of every other RNG, so a resume sees the same order
    return order


def _loss(model, ex, device):
    import torch
    ids = torch.tensor([ex["ids"]], device=device)
    labels = torch.tensor([ex["labels"]], device=device)
    return model(input_ids=ids, attention_mask=torch.ones_like(ids), labels=labels).loss


def _tune_loss(model, examples, device) -> float | None:
    import torch
    if not examples:
        return None
    model.eval()
    with torch.no_grad():
        out = float(sum(_loss(model, e, device).item() for e in examples) / len(examples))
    model.train()
    return out


def _atomic_save(obj, path: Path) -> None:
    import torch
    tmp = path.with_name(path.name + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def _rng_state():
    import torch
    st = {"torch": torch.get_rng_state()}
    if torch.cuda.is_available():
        st["cuda"] = torch.cuda.get_rng_state_all()
    return st


def _set_rng(st):
    import torch
    torch.set_rng_state(st["torch"])
    if "cuda" in st and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(st["cuda"])


class Killed(BaseException):
    """Raised by tests through `on_step` to simulate a kill after a step."""


def train(model, train_examples, tune_examples, run_dir: Path, *, cfg: TrainConfig = CONFIG, max_steps: int | None = None, checkpoint_every: int | None = None,
          log_every: int | None = None, on_step=None, log=None, track=None, device: str = "cpu") -> dict:
    """Train `model` (already a peft model) on `train_examples`. Resumes from run_dir/checkpoint.pt when it exists. Returns the final record.
    checkpoint_every / log_every / max_steps exist for the smoke test; a real run checkpoints and logs at every epoch end."""
    import torch
    if max_steps is not None and max_steps <= 0:
        raise TrainRefused("max_steps must be positive; 0 does not mean 'no cap'")
    torch.manual_seed(cfg.seed)                                            # a fresh run starts from seed 0 (dropout masks); a resume then loads its saved state
    log = log or (lambda msg: None)
    track = track or (lambda step, metrics: None)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=cfg.learning_rate)
    spe = steps_per_epoch(len(train_examples), cfg)
    total = spe * cfg.epochs
    sched = make_schedule(opt, total, cfg)
    stop_at = total if max_steps is None else min(total, max_steps)
    ckpt = run_dir / "checkpoint.pt"
    step, history, epoch_losses = 0, [], []
    if ckpt.exists():
        from peft import set_peft_model_state_dict
        state = torch.load(ckpt, weights_only=True)
        set_peft_model_state_dict(model, state["adapter"])
        opt.load_state_dict(state["optimizer"])
        sched.load_state_dict(state["scheduler"])
        _set_rng(state["rng"])
        step, history, epoch_losses = state["step"], state["history"], state["epoch_losses"]
        log(f"resumed at step {step}")
    model.train()
    t_mark, tokens_since = time.monotonic(), 0
    use_cuda = str(device).startswith("cuda") and torch.cuda.is_available()          # VRAM is measured only when the model really is on the GPU
    peak = lambda: (torch.cuda.max_memory_allocated() / 2 ** 30) if use_cuda else None   # noqa: E731
    if use_cuda:
        torch.cuda.reset_peak_memory_stats()
    step_seconds = []

    def save_checkpoint():
        from peft import get_peft_model_state_dict
        _atomic_save({"step": step, "adapter": get_peft_model_state_dict(model), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
                      "rng": _rng_state(), "history": history, "epoch_losses": epoch_losses}, ckpt)

    while step < stop_at:
        epoch, offset = divmod(step, spe)
        order = _epoch_order(len(train_examples), epoch, cfg.seed)
        group = [train_examples[i] for i in order[offset * cfg.effective_batch:(offset + 1) * cfg.effective_batch]]
        t0 = time.monotonic()
        opt.zero_grad(set_to_none=True)
        total_loss = 0.0
        for ex in group:                                                    # micro-batch 1, gradients accumulated over the group
            loss = _loss(model, ex, device) / len(group)
            loss.backward()
            total_loss += loss.item()
            tokens_since += len(ex["ids"])
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
        step += 1
        step_seconds.append(time.monotonic() - t0)
        epoch_losses.append(total_loss)
        epoch_end = step % spe == 0
        if epoch_end or (log_every and step % log_every == 0) or step == stop_at:
            now = time.monotonic()
            rec = {"step": step, "epoch": math.ceil(step / spe), "train_loss": sum(epoch_losses) / len(epoch_losses), "lr": sched.get_last_lr()[0],
                   "tokens_per_s": tokens_since / max(now - t_mark, 1e-9), "peak_vram_gb": peak(),
                   "tune_loss": _tune_loss(model, tune_examples, device) if epoch_end or step == stop_at else None}
            history.append(rec)
            log(json.dumps(rec))
            track(step, rec)
            t_mark, tokens_since = now, 0
            if epoch_end:
                epoch_losses = []
        if epoch_end or (checkpoint_every and step % checkpoint_every == 0):
            save_checkpoint()
        if on_step:
            on_step(step)
    save_checkpoint()
    return {"steps": step, "total_steps": total, "history": history, "peak_vram_gb": peak(),
            "seconds_per_step": sum(step_seconds) / len(step_seconds) if step_seconds else None}


def resource_triggers(result: dict, cfg: TrainConfig = CONFIG) -> dict:
    """O-1 measurements, recorded and never acted on. None = not measurable here (a CPU smoke run); the fallback is LEAD's decision."""
    vram = result.get("peak_vram_gb")
    sps = result.get("seconds_per_step")
    hours = sps * result["total_steps"] / 3600 if sps is not None else None
    return {"trigger1_fits_3_2_gb": None if vram is None else vram <= 3.2, "peak_vram_gb": vram,
            "trigger2_projected_hours": hours, "trigger2_over_12h": None if hours is None else hours > 12,
            "measured_on": "cuda" if vram is not None else "cpu (smoke: not a real measurement)",
            "note": "a failed trigger is reported only; the model fallback is LEAD's decision (O-1)"}
