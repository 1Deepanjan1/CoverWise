"""Structured (JSON) model output, validated before anything uses it (P6).

complete_json() asks a chat model for one JSON object and checks it against a Pydantic schema. It never raises for
model problems: every failure becomes an error code, so the caller falls back to its deterministic path.

Error codes: BUDGET_EXCEEDED (daily token cap; no call made), RATE_LIMITED (429 after the bounded retries),
TIMEOUT, MODEL_ERROR (other provider/network errors), OUTPUT_BLOCKED (output guardrail), MALFORMED_OUTPUT (not one
JSON object, or too long), INVALID_OUTPUT (JSON that does not match the schema).
"""

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from .guardrails import check_model_output
from .usage import BudgetExceeded

logger = logging.getLogger("coverwise.ai.structured")
MAX_RAW_CHARS = 4000
_FENCE = re.compile(r"\A```(?:json)?\s*(.*?)\s*```\Z", re.S)


@dataclass
class StructuredResult:
    value: BaseModel | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.value is not None


def error_code(exc: Exception) -> str:
    if isinstance(exc, BudgetExceeded):
        return "BUDGET_EXCEEDED"
    name = type(exc).__name__
    if name == "RateLimitError":
        return "RATE_LIMITED"
    if name in ("APITimeoutError", "TimeoutError", "ReadTimeout", "TimeoutException"):
        return "TIMEOUT"
    return "MODEL_ERROR"


def parse_json_object(raw: str) -> Any:
    """One JSON object, optionally inside a ```json fence. Raises ValueError otherwise."""
    text = (raw or "").strip()
    if len(text) > MAX_RAW_CHARS:
        raise ValueError("too long")
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def complete_json(model, messages: list[dict], schema: type[BaseModel], max_tokens: int = 300) -> StructuredResult:
    try:
        raw = model.complete(messages, max_tokens=max_tokens, json_mode=True)
    except Exception as exc:  # noqa: BLE001 - every provider failure has a deterministic fallback
        code = error_code(exc)
        logger.warning("structured_call_failed", extra={"error": code, "error_type": type(exc).__name__})
        return StructuredResult(None, code)
    if not check_model_output(raw or "").allowed:
        return StructuredResult(None, "OUTPUT_BLOCKED")
    try:
        data = parse_json_object(raw)
    except ValueError:  # json.JSONDecodeError is a ValueError
        return StructuredResult(None, "MALFORMED_OUTPUT")
    try:
        return StructuredResult(schema.model_validate(data))
    except ValidationError:
        return StructuredResult(None, "INVALID_OUTPUT")
