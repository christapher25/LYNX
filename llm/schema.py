"""The strict output schema (LLM_PREREG section 5, LLM-2): anything off-schema, extra or unparseable is REFUSED, never repaired."""
from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

EVENT_TYPES = ("results_beat", "results_miss", "guidance_up", "guidance_down", "order_win", "capex_announcement", "rating_upgrade",
               "rating_downgrade", "regulatory_action", "promoter_buy", "promoter_sell", "pledge_increase", "pledge_release", "mna",
               "litigation", "management_change", "qip_fundraise", "other")
POLARITIES = ("-", "0", "+")
MAGNITUDES = ("minor", "material", "transformative")
HORIZONS = ("immediate", "short", "medium", "long")
POLARITY_INT = {"-": -1, "0": 0, "+": 1}

EventType = Literal[EVENT_TYPES]        # type: ignore[valid-type]
Polarity = Literal["-", "0", "+"]
Magnitude = Literal["minor", "material", "transformative"]
Horizon = Literal["immediate", "short", "medium", "long"]


class SchemaRefusal(ValueError):
    """The model output is not exactly the schema. The item is refused; nothing is repaired."""


class Extraction(BaseModel):
    """is_event false: no other field may be present. is_event true: every field is present and source_span is non-empty."""
    model_config = ConfigDict(extra="forbid", strict=True)

    is_event: bool
    event_type: Optional[EventType] = None
    polarity: Optional[Polarity] = None
    magnitude: Optional[Magnitude] = None
    horizon: Optional[Horizon] = None
    source_span: Optional[str] = None

    @model_validator(mode="after")
    def _all_or_nothing(self):
        fields = (self.event_type, self.polarity, self.magnitude, self.horizon, self.source_span)
        if not self.is_event:
            if any(f is not None for f in fields):
                raise ValueError("a non-event carries no other field")
        else:
            if any(f is None for f in fields):
                raise ValueError("an event carries event_type, polarity, magnitude, horizon and source_span")
            if not self.source_span.strip():
                raise ValueError("source_span is empty")
        return self


def parse_output(raw: str) -> Extraction:
    """The whole model output must be one JSON object that is exactly the schema. No code fences stripped, no text around it skipped, no
    field coerced, no value corrected."""
    if not isinstance(raw, str):
        raise SchemaRefusal("output is not text")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SchemaRefusal(f"output is not JSON ({exc.__class__.__name__})") from exc
    if not isinstance(data, dict):
        raise SchemaRefusal("output is not a JSON object")
    try:
        return Extraction.model_validate(data)
    except ValidationError as exc:
        raise SchemaRefusal("output is off-schema: " + "; ".join(sorted({e["type"] for e in exc.errors()}))) from exc
