"""The signal snapshot contract (schema_version 1) and its validator.

The API serves exactly one file, config.SIGNAL_SNAPSHOT_PATH, after validating it against these models. Extra fields are forbidden at every
level, so a row can carry neither its own disclaimer nor a stop or a target: the current baseline is hold-to-horizon (M3_PREREG section 3:
entry at the next session's open, exit at the horizon-end close, no stop, no target) and a missing value is never invented. A file that
fails validation is not served at all (load_snapshot returns None), never partly.

    python -m api.snapshot validate PATH      # exit 0 valid, 1 invalid or unreadable
"""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator, model_validator

ENTRY_RULE = "next session open"


def exit_rule(horizon: int) -> str:
    return f"close of session {horizon} after entry"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Gate(_Strict):
    q: float = Field(gt=0, le=1, allow_inf_nan=False)
    cap: StrictInt = Field(ge=1)
    arm: str = Field(min_length=1)


class SignalRow(_Strict):
    symbol: str = Field(min_length=1)
    horizon: StrictInt = Field(ge=1)
    entry_rule: Literal["next session open"]
    exit_rule: str
    percentile: float = Field(ge=0, le=1, allow_inf_nan=False)
    published: StrictBool
    rank: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def _exit_matches_horizon(self):
        if self.exit_rule != exit_rule(self.horizon):
            raise ValueError(f"exit_rule must be {exit_rule(self.horizon)!r} for horizon {self.horizon}")
        return self


class Snapshot(_Strict):
    schema_version: Literal[1]
    decision_date: date
    generated_at_utc: datetime
    model_version: str = Field(min_length=1)
    gate: Gate
    source: str = Field(min_length=1)
    horizons: list[StrictInt] = Field(min_length=1)
    signals: list[SignalRow]

    @field_validator("generated_at_utc")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("generated_at_utc must carry a time zone")
        return v

    @model_validator(mode="after")
    def _consistent(self):
        if len(set(self.horizons)) != len(self.horizons):
            raise ValueError("horizons must be unique")
        keys = [(r.symbol, r.horizon) for r in self.signals]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate (symbol, horizon) row")
        for h in set(r.horizon for r in self.signals):
            if h not in self.horizons:
                raise ValueError(f"signal horizon {h} is not in horizons")
            rows = sorted((r for r in self.signals if r.horizon == h), key=lambda r: r.rank)
            if len({r.rank for r in rows}) != len(rows):
                raise ValueError(f"duplicate rank within horizon {h}")
            if any(a.percentile < b.percentile for a, b in zip(rows, rows[1:])):
                raise ValueError(f"rank order contradicts percentile order within horizon {h} (rank 1 = highest percentile)")
        return self


def parse_snapshot(raw: bytes | str) -> Snapshot:
    """Raises ValidationError (a ValueError) on any violation, including malformed JSON."""
    return Snapshot.model_validate_json(raw)


def load_snapshot(path) -> Snapshot | None:
    """The validated snapshot, or None when the path is unset, missing, unreadable or invalid. Logs the file NAME only."""
    if path is None:
        return None
    p = Path(path)
    try:
        return parse_snapshot(p.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError, ValueError, RecursionError) as e:
        logger.warning("signal snapshot {} is invalid and is not served: {}", p.name, str(e).splitlines()[0])
        return None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "validate":
        print("usage: python -m api.snapshot validate PATH", file=sys.stderr)
        return 2
    p = Path(argv[1])
    try:
        s = parse_snapshot(p.read_bytes())
    except OSError as e:
        print(f"INVALID: cannot read {p}: {e.strerror}")
        return 1
    except (ValidationError, ValueError) as e:
        print(f"INVALID: {p}\n{e}")
        return 1
    published = sum(r.published for r in s.signals)
    print(f"OK: {p} schema_version {s.schema_version}, decision_date {s.decision_date}, {len(s.signals)} rows, {published} published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
