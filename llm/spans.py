"""The verbatim span check (LLM-2): source_span must be an exact substring of the masked text the model saw; then it is unmasked. A span that is
not verbatim means the FACT IS DROPPED with a reason, never fixed."""
from __future__ import annotations

from llm.masking import MaskedText, unmask_span


def check_span(seen: MaskedText, span: str):
    """(unmasked_span, None) when the span is verbatim in what the model saw, else (None, reason)."""
    if not span or not span.strip():
        return None, "source_span empty"
    if span not in seen.text:
        return None, "source_span not verbatim in the text the model saw"
    unmasked = unmask_span(seen, span)
    if unmasked is None or unmasked not in seen.original:
        return None, "source_span cannot be mapped back to the announcement"
    return unmasked, None
