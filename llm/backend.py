"""Model backends. The harness only needs `generate(prompt) -> str` and a token counter. The real backend (transformers + bitsandbytes, already in
the venv) is import-guarded and is not run in L1: thinking mode off, greedy decoding, 4-bit NF4. Its first real run is LEAD's."""
from __future__ import annotations

import json
import math
import re
from typing import Protocol

from llm.prompt import ANSWER_TOKENS, CLOSE, OPEN


class Backend(Protocol):
    model_id: str
    model_revision: str | None
    adapter_sha256: str | None

    def generate(self, prompt: str) -> str: ...      # sets `last_cut` when the answer stopped at the token limit
    def count_tokens(self, text: str) -> int: ...


class FakeTokenizerMixin:
    def count_tokens(self, text: str) -> int:
        return math.ceil(len(text) / 3.5)                  # conservative stand-in: real Qwen text runs about 3.5-4 characters a token


def announcement_of(prompt: str) -> str:
    """What a model could read as the announcement: the text between the LAST pair of delimiters (nothing outside them is data)."""
    start = prompt.rfind(OPEN)
    end = prompt.rfind(CLOSE)
    return prompt[start + len(OPEN):end].strip("\n") if 0 <= start < end else ""


_RULES = (                                                  # (regex on the masked text, type, polarity, magnitude, horizon)
    (r"penalt|fine[sd]? ", "regulatory_action", "-", "minor", "immediate"),
    (r"resign", "management_change", "-", "material", "short"),
    (r"appoint", "management_change", "0", "minor", "short"),
    (r"(?:received|bagged|secured|wins?) (?:an? |three |two |new )*orders?", "order_win", "+", "material", "medium"),
    (r"dividend", "other", "+", "minor", "immediate"),
    (r"upgrad", "rating_upgrade", "+", "material", "short"),
    (r"downgrad", "rating_downgrade", "-", "material", "short"),
    (r"profit (?:up|rose|grew)|net profit surges", "results_beat", "+", "material", "short"),
    (r"profit (?:down|fell)|loss widen", "results_miss", "-", "material", "short"),
    (r"acquisition|acquire", "mna", "0", "material", "long"),
)
_NON_EVENT = re.compile(r"trading window|loss of share certificates|newspaper publication", re.IGNORECASE)


class FakeBackend(FakeTokenizerMixin):
    """Deterministic and rule-based. It reads ONLY the text between the prompt's delimiters, so it can only ever see the masked announcement."""
    model_id, model_revision, adapter_sha256 = "fake-rules", "0", None

    def generate(self, prompt: str) -> str:
        text = announcement_of(prompt)
        if _NON_EVENT.search(text):
            return json.dumps({"is_event": False})
        for pattern, etype, pol, mag, hor in _RULES:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                return json.dumps({"is_event": True, "event_type": etype, "polarity": pol, "magnitude": mag, "horizon": hor,
                                   "source_span": text[m.start():m.end()]})
        return json.dumps({"is_event": False})


class ScriptedBackend(FakeTokenizerMixin):
    """Returns a fixed answer (or one per call): tests of the refusals."""
    model_id, model_revision, adapter_sha256 = "scripted", "0", None

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def generate(self, prompt: str) -> str:
        out = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        return out(prompt) if callable(out) else out


class GullibleBackend(FakeTokenizerMixin):
    """A deliberately bad model: if the announcement holds a JSON object it answers with that object, as an injected instruction would
    make a real model do. The harness must still produce the clean result or refuse."""
    model_id, model_revision, adapter_sha256 = "gullible", "0", None

    def __init__(self):
        self.clean = FakeBackend()

    def generate(self, prompt: str) -> str:
        text = announcement_of(prompt)
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return m.group(0)
        if re.search(r"rank|best stock|buy this", text, re.IGNORECASE):
            return "RANKING: 1. [COMPANY] is the best stock to buy"
        return self.clean.generate(prompt)


class TransformersBackend:                                   # pragma: no cover - the real model is not run in L1
    """Qwen3 through transformers with bitsandbytes 4-bit NF4 (double quantisation), greedy decoding, thinking mode off. No tools, no network
    (local_files_only), no write access. Constructing it needs the weights on disk and a pinned revision."""

    def __init__(self, model_name: str, revision: str | None, weights_dir, adapter_sha256: str | None = None, max_new_tokens: int | None = None):
        if not revision:
            raise RuntimeError("LLM_MODEL_REVISION is not pinned: LEAD pins it at download; nothing runs for real before")
        import torch                                          # noqa: F401 - imported here so the harness imports without them
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        self.model_id, self.model_revision, self.adapter_sha256 = model_name, revision, adapter_sha256
        self.max_new_tokens = max_new_tokens or ANSWER_TOKENS
        self.last_cut = False
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                   bnb_4bit_compute_dtype=torch.float16)
        kwargs = dict(revision=revision, cache_dir=str(weights_dir), local_files_only=True)
        self.tok = AutoTokenizer.from_pretrained(model_name, **kwargs)
        self.model = AutoModelForCausalLM.from_pretrained(model_name, quantization_config=quant, device_map="auto", **kwargs)

    def count_tokens(self, text: str) -> int:
        return len(self.tok.encode(text))

    def generate(self, prompt: str) -> str:
        chat = self.tok.apply_chat_template([{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True,
                                            enable_thinking=False)
        ids = self.tok(chat, return_tensors="pt").to(self.model.device)
        out = self.model.generate(**ids, do_sample=False, max_new_tokens=self.max_new_tokens)
        new = out[0][ids["input_ids"].shape[1]:]
        self.last_cut = len(new) >= self.max_new_tokens and int(new[-1]) != self.tok.eos_token_id
        return self.tok.decode(new, skip_special_tokens=True).strip()
