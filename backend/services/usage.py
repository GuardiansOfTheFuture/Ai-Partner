"""Per-call token telemetry for ChatTongyi. Never log a prompt or response."""
import logging
import os
from decimal import Decimal, InvalidOperation

from langchain_core.callbacks import BaseCallbackHandler

log = logging.getLogger(__name__)


def token_counts(result):
    generations = getattr(result, "generations", None)
    message = getattr(generations[0][0], "message", None) if generations and generations[0] else None
    meta = getattr(message, "response_metadata", None) or {}
    provider = getattr(result, "llm_output", None) or {}
    # Use one source, even if a provider exposes the same usage in several places.
    for data in (getattr(message, "usage_metadata", None), meta.get("token_usage"),
                 meta.get("usage"), provider.get("token_usage"), provider.get("usage")):
        if not isinstance(data, dict):
            continue
        x = data.get("input_tokens", data.get("prompt_tokens"))
        y = data.get("output_tokens", data.get("completion_tokens"))
        if type(x) is int and type(y) is int and min(x, y) >= 0 and x + y > 0:
            return x, y
    return None, None


def estimate(model, x, y):
    if not model or model != os.getenv("LLM_PRICE_MODEL") or x is None or y is None:
        return "unknown"
    try:
        a, b = (Decimal(os.environ[f"LLM_{side}_CNY_PER_MILLION"]) for side in ("INPUT", "OUTPUT"))
        if any(not rate.is_finite() or rate < 0 or abs(rate.adjusted()) > 12 for rate in (a, b)):
            return "unknown"
        return format((x * a + y * b) / 1_000_000, "f")
    except (KeyError, InvalidOperation, ValueError):
        return "unknown"


class UsageLogger(BaseCallbackHandler):
    def __init__(self, model):
        self.model = model

    def on_llm_end(self, response, **kwargs):
        x, y = token_counts(response)
        log.info("llm_usage model=%s status=ok input_tokens=%s output_tokens=%s estimated_cny=%s",
                 self.model, x if x is not None else "unknown", y if y is not None else "unknown",
                 estimate(self.model, x, y))

    def on_llm_error(self, error, **kwargs):
        log.info("llm_usage model=%s status=error estimated_cny=unknown", self.model)
