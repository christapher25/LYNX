"""DATA-1: the personal-field register. Exactly three launch fields (owner, 2026-12-09); any other personal field needs the owner's approval
first. docs/security/PERSONAL_DATA.md is the human copy and a test pins that the two agree."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FieldSpec:
    purpose: str
    retention: str


PERSONAL_FIELDS: dict[str, FieldSpec] = {
    "email": FieldSpec("Sign-in recovery and service notices",
                       "Purged within 30 days after the account is deleted"),
    "payment_reference": FieldSpec("Order and payment identifier from the payment provider, for refunds and accounts",
                                   "Kept for the statutory accounting period (a configuration value the owner confirms with an accountant)"),
    "device_label": FieldSpec("Name the user gives a registered device, so they can recognise and revoke it",
                              "Purged within 30 days after the account is deleted"),
}
INDEXED_FIELDS = ("email",)                                  # fields that also carry a blind index (DATA-4)

# Field names that look personal. A model field matching one of these must be in the register.
_PERSONAL_HINT = re.compile(r"(e?mail|phone|mobile|msisdn|address|card|pan_?number|aadhaar|passport|birth|dob|first_?name|last_?name|"
                            r"full_?name|user_?name|payment|device_?(label|name|id)|ip_?addr)", re.I)


def unregistered_personal_fields(models) -> list[str]:
    """`Model.field` for every pydantic model field whose name looks personal but is not in the register."""
    bad = []
    for model in models:
        for field in getattr(model, "model_fields", {}):
            if _PERSONAL_HINT.search(field) and field not in PERSONAL_FIELDS and field != "email_idx":
                bad.append(f"{model.__name__}.{field}")
    return sorted(bad)


def unregistered_personal_columns(metadata) -> list[str]:
    """`table.column` for every SQLAlchemy column whose name looks personal but is not in the register (R23-1b: the user store's tables are checked too)."""
    bad = []
    for table in metadata.tables.values():
        for col in table.columns:
            if _PERSONAL_HINT.search(col.name) and col.name not in PERSONAL_FIELDS and col.name != "email_idx":
                bad.append(f"{table.name}.{col.name}")
    return sorted(bad)


def parse_register_doc(path: Path) -> dict[str, tuple[str, str]]:
    """The register table of PERSONAL_DATA.md: | `field` | purpose | retention |."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*`([a-z_]+)`\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*$", line)
        if m:
            out[m.group(1)] = (m.group(2), m.group(3))
    return out
