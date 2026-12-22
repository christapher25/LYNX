"""L4c: the company-name invariance check as a runnable step (LLM_PREREG section 5), and what identifies an extraction's settings.

Every fixture below is invented (no real company, no announcement from the item file). Each is run with its own company and with the three substitutes;
the result file says which model, revision, template and settings produced it, so the evaluator can refuse a file from any other run."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import pandas as pd

from llm import evaluate as ev
from llm import prompt as prompt_mod
from llm.extract import Extractor, SymbolMaster

_AT = datetime(2026, 3, 2, 4, 30, tzinfo=timezone.utc)
_OWN = ("QZALPHA", "INEQZ0A01010", "Quillon Alloys Limited")
SUBSTITUTES = (("QZBRAVO", "INEQZ0B01018", "Brindle Pharma Limited"), ("QZCEDAR", "INEQZ0C01016", "Cedarvane Power Limited"),
               ("QZDELTA", "INEQZ0D01014", "Dunmoor Textiles Limited"))
_TEXTS = (
    "Quillon Alloys Limited has received an order worth Rs 120 crore from a state utility.",
    "Quillon Alloys Limited informs that a penalty of Rs 2 lakh has been levied on the company by the exchange.",
    "Quillon Alloys Limited informs that the Chief Financial Officer has resigned with effect from today.",
    "The board of Quillon Alloys Limited has recommended a final dividend of Rs 3 per share.",
    "Quillon Alloys Limited informs about the closure of the trading window from the first of next month.",
    "The credit rating of Quillon Alloys Limited has been upgraded to AA by the rating agency.",
    "Quillon Alloys Limited approves the acquisition of a 51 percent stake in a components maker.",
)
FIXTURES = tuple({"id": f"inv{k}", "symbol": _OWN[0], "isin": _OWN[1], "name": _OWN[2], "published_at": _AT, "text": t} for k, t in enumerate(_TEXTS))


def template_sha(template_id: str) -> str:
    return hashlib.sha256(prompt_mod.TEMPLATES[template_id].encode("utf-8")).hexdigest()


def settings_sha(adapter_sha256: str | None) -> str:
    body = {"max_tokens": prompt_mod.MAX_TOKENS, "answer_tokens": prompt_mod.ANSWER_TOKENS, "chat_tokens": prompt_mod.CHAT_TOKENS,
            "adapter_sha256": adapter_sha256}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def run(backend, sessions, template_id: str) -> dict:
    companies = [_OWN, *SUBSTITUTES]
    master = SymbolMaster(pd.DataFrame(companies, columns=["symbol", "isin", "name"]))
    extractor = Extractor(backend, master, sessions, template_id=template_id)
    statuses: dict = {}

    def extract(item):
        result = extractor.extract(item)
        statuses[result.status] = statuses.get(result.status, 0) + 1
        return result

    changes = ev.check_invariance(extract, FIXTURES, SUBSTITUTES)
    return {"model_id": backend.model_id, "model_revision": backend.model_revision, "template_sha256": template_sha(template_id),
            "settings_sha256": settings_sha(backend.adapter_sha256), "fixtures": len(FIXTURES), "statuses": statuses, "changes": changes,
            "at": datetime.now(timezone.utc).isoformat()}
