"""The extraction harness (L1): one announcement in, zero or one event record out. Extractive only; the model's words are checked, never trusted.

Order for one item: refuse a secret-looking text -> mask names -> build the prompt inside the token budget -> the backend answers -> the answer must be
exactly the schema (else REFUSED) -> a non-event writes no row -> source_span must be verbatim in the masked text the model saw (else the fact is
DROPPED) -> unmask the span -> usable_from from the publication time through data/publication.py (19:00 IST cutoff)."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import pandas as pd

from api.privacy import scrubber
from data import publication
from llm import masking, prompt as prompt_mod, spans
from llm.schema import POLARITY_INT, SchemaRefusal, parse_output

_SUFFIX = re.compile(r"\s+(?:limited|ltd\.?)$", re.IGNORECASE)


@dataclass(frozen=True)
class Item:
    id: str                       # NSE SEQ_ID
    symbol: str
    isin: str
    published_at: datetime        # timezone-aware
    text: str


class SymbolMaster:
    """symbol, isin, name of every listed company (the announcing company's aliases and the 'other' names to mask)."""

    def __init__(self, frame: pd.DataFrame):
        need = {"symbol", "isin", "name"}
        if need - set(frame.columns):
            raise ValueError(f"symbol master lacks columns {sorted(need - set(frame.columns))}")
        self.frame = frame[["symbol", "isin", "name"]].dropna().astype(str).drop_duplicates().reset_index(drop=True)
        self._aliases = {row.symbol: self._variants(row.name) for row in self.frame.itertuples()}
        self._all = sorted({(a, row.symbol) for row in self.frame.itertuples() for a in self._variants(row.name)})

    @staticmethod
    def _variants(name: str) -> list[str]:
        short = _SUFFIX.sub("", name).strip()
        return [name] + ([short] if short and short != name and len(short) >= 4 else [])

    def own_names(self, symbol: str, isin: str) -> list[str]:
        return list(self._aliases.get(symbol, [])) + [symbol, isin]

    def other_names(self, symbol: str, text: str) -> list[str]:
        """Names of the other companies that occur in `text` (a cheap substring pre-filter keeps the pattern small)."""
        low = " ".join(text.lower().split())
        return [a for a, sym in self._all if sym != symbol and " ".join(a.lower().split()) in low]


@dataclass
class Result:
    status: str                    # event | non_event | dropped | refused | answer_cut
    reason: str | None = None
    row: dict | None = None
    ledger: dict = field(default_factory=dict)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_row(row: dict) -> None:
    """A row whose usable_from is before its publication date is refused (LLM_PREREG section 6)."""
    uf, pub = row.get("usable_from"), pd.Timestamp(row["published_at"]).tz_convert(publication.IST).date()
    if uf is not None and uf < pub:
        raise ValueError(f"usable_from {uf} is before the publication date {pub}")


class Extractor:
    def __init__(self, backend, master: SymbolMaster, sessions, *, template_id: str = "A", clock=None):
        self.backend, self.master, self.template_id = backend, master, template_id
        self.sessions = list(sessions)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def model_version(self) -> str:
        b = self.backend
        return f"{b.model_id}@{b.model_revision or 'unpinned'}+{b.adapter_sha256 or 'prompt-only'}"

    def extract(self, item: Item) -> Result:
        led = {"id": item.id, "symbol": item.symbol}
        # The secret check runs on the prompt (below), i.e. on what the model will see: the scrubber caps a message at 8,000 characters, so checking the whole
        # original would refuse every long benign announcement that the 512-token truncation exists for. The cut-off part never leaves this function.
        masked = masking.mask(item.text, self.master.own_names(item.symbol, item.isin), self.master.other_names(item.symbol, item.text))
        try:
            p = prompt_mod.build_prompt(self.template_id, masked.text, self.backend.count_tokens)
        except prompt_mod.PromptRefused as exc:
            return Result("refused", str(exc), ledger=led)
        seen = masking.MaskedText(p.announcement, masked.original, tuple(r for r in masked.replacements if r[1] <= len(p.announcement)), masked.others)
        if scrubber.scrub(p.text) != p.text:
            return Result("refused", "prompt would hold a secret or personal-data pattern", ledger=led)
        raw = self.backend.generate(p.text)
        if scrubber.scrub(raw) != raw:
            return Result("refused", "model output holds a secret or personal-data pattern", ledger=led)
        if getattr(self.backend, "last_cut", False):                  # half an answer is not judged, even if it happens to parse
            return Result("answer_cut", "the answer stopped at the token limit", ledger=led)
        try:
            out = parse_output(raw)
        except SchemaRefusal as exc:
            return Result("refused", str(exc), ledger=led)
        if not out.is_event:
            return Result("non_event", ledger=led)
        span, why = spans.check_span(seen, out.source_span)
        if span is None:
            return Result("dropped", why, ledger={**led, "dropped_span": out.source_span})
        usable = publication.usable_from(item.published_at, self.sessions)
        version = self.model_version
        row = {
            "event_id": _sha(item.id + version), "entity_id": f"NSE:{item.isin}", "event_type": out.event_type,
            "polarity": POLARITY_INT[out.polarity], "magnitude": out.magnitude, "horizon": out.horizon, "source_span": span,
            "published_at": pd.Timestamp(item.published_at), "usable_from": usable, "seq_id": item.id,
            "model_version": version, "prompt_id": self.template_id,
            "model_id": self.backend.model_id, "model_revision": self.backend.model_revision,
            "adapter_sha256": self.backend.adapter_sha256, "extracted_at": pd.Timestamp(self.clock()),
            "masked_text_sha256": _sha(p.announcement), "truncated": p.truncated,
        }
        validate_row(row)
        return Result("event", row=row, ledger=led)
