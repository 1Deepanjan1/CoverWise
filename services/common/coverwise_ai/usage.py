"""Token budget and usage accounting for Azure OpenAI calls.

How the daily cap stays safe with concurrent requests and retries:
1. Before every attempt, reserve the most it could cost (estimated input + max output tokens).
   The reservation is checked against the limit atomically in a SQLite file shared by every
   service process on this machine, so two services or two requests can't both slip under the cap.
2. After the attempt, replace the reservation with the real usage reported by Azure.
   Rate-limited (429) attempts are not billed and cost 0; other failures are charged their input estimate.
3. Each retry is a new attempt with its own reservation, and a semaphore limits simultaneous calls per process.
Reservations left by a crashed process only make the cap stricter until the next UTC day.
"""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import settings

logger = logging.getLogger("coverwise.ai.usage")
CHARS_PER_TOKEN = 4


class BudgetExceeded(RuntimeError):
    """The daily AI token limit would be exceeded; the call was not made."""


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


def estimate_messages(messages: list[dict]) -> int:
    return sum(estimate_tokens(m.get("content") or "") + 4 for m in messages) + 3


@dataclass
class Usage:
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens + self.embedding_tokens

    def cost_usd(self) -> float:
        p = settings.prices_per_million()
        uncached = max(0, self.prompt_tokens - self.cached_tokens)
        return (
            uncached * p["chat_input"]
            + self.cached_tokens * p["chat_cached_input"]
            + self.completion_tokens * p["chat_output"]
            + self.embedding_tokens * p["embedding"]
        ) / 1_000_000


class TokenBudget:
    """Daily token cap persisted in SQLite (works across processes on one machine)."""

    def __init__(self, path: str | Path, daily_limit: int, clock: Callable[[], datetime] | None = None):
        self.path = str(path)
        self.daily_limit = daily_limit
        self._clock = clock or (lambda: datetime.now(UTC))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS usage_day (day TEXT PRIMARY KEY, used INTEGER NOT NULL DEFAULT 0, "
                "reserved INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0, refused INTEGER NOT NULL "
                "DEFAULT 0, prompt_tokens INTEGER NOT NULL DEFAULT 0, cached_tokens INTEGER NOT NULL DEFAULT 0, "
                "completion_tokens INTEGER NOT NULL DEFAULT 0, embedding_tokens INTEGER NOT NULL DEFAULT 0, "
                "cost_usd REAL NOT NULL DEFAULT 0)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)  # explicit transactions below
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _day(self) -> str:
        return self._clock().strftime("%Y-%m-%d")

    def reserve(self, tokens: int) -> str:
        """Reserve tokens for one attempt or raise BudgetExceeded. Returns the day key for release()."""
        day = self._day()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")  # serialises reservations across threads and processes
            conn.execute("INSERT OR IGNORE INTO usage_day(day) VALUES (?)", (day,))
            used, reserved = conn.execute("SELECT used, reserved FROM usage_day WHERE day = ?", (day,)).fetchone()
            if used + reserved + tokens > self.daily_limit:
                conn.execute("UPDATE usage_day SET refused = refused + 1 WHERE day = ?", (day,))
                conn.execute("COMMIT")
                logger.warning(
                    "ai_budget_exceeded",
                    extra={"used": used, "reserved": reserved, "requested": tokens, "limit": self.daily_limit},
                )
                raise BudgetExceeded("Daily AI usage limit reached")
            conn.execute("UPDATE usage_day SET reserved = reserved + ? WHERE day = ?", (tokens, day))
            conn.execute("COMMIT")
            return day
        except BudgetExceeded:
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def release(self, day: str, reserved: int, usage: Usage) -> None:
        """Replace a reservation with actual usage."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE usage_day SET reserved = MAX(0, reserved - ?), used = used + ?, calls = calls + 1, "
                "prompt_tokens = prompt_tokens + ?, cached_tokens = cached_tokens + ?, "
                "completion_tokens = completion_tokens + ?, embedding_tokens = embedding_tokens + ?, "
                "cost_usd = cost_usd + ? WHERE day = ?",
                (
                    reserved,
                    usage.total,
                    usage.prompt_tokens,
                    usage.cached_tokens,
                    usage.completion_tokens,
                    usage.embedding_tokens,
                    usage.cost_usd(),
                    day,
                ),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()

    def today(self) -> dict:
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM usage_day WHERE day = ?", (self._day(),)).fetchone()
        data = (
            dict(row)
            if row
            else {
                "day": self._day(),
                "used": 0,
                "reserved": 0,
                "calls": 0,
                "refused": 0,
                "prompt_tokens": 0,
                "cached_tokens": 0,
                "completion_tokens": 0,
                "embedding_tokens": 0,
                "cost_usd": 0.0,
            }
        )
        data["limit"] = self.daily_limit
        data["remaining"] = max(0, self.daily_limit - data["used"] - data["reserved"])
        return data


_budget: TokenBudget | None = None
_budget_lock = threading.Lock()
_semaphore: threading.BoundedSemaphore | None = None


def get_budget() -> TokenBudget:
    global _budget
    with _budget_lock:
        if _budget is None:
            _budget = TokenBudget(settings.usage_db_path(), settings.daily_token_limit())
        return _budget


def _get_semaphore() -> threading.BoundedSemaphore:
    global _semaphore
    with _budget_lock:
        if _semaphore is None:
            _semaphore = threading.BoundedSemaphore(settings.max_concurrent_calls())
        return _semaphore


def _is_retryable(exc: Exception) -> bool:
    name = type(exc).__name__
    return name in {"RateLimitError", "APITimeoutError", "APIConnectionError", "InternalServerError"}


class ReservedCall:
    """Holds one reservation for a streamed call; set `.usage` when the stream reports it."""

    def __init__(self, budget: TokenBudget, estimate: int, input_estimate: int):
        self.budget = budget
        self.estimate = estimate
        self.input_estimate = input_estimate
        self.usage: Usage | None = None


@contextmanager
def reserved_call(estimate: int, input_estimate: int, budget: TokenBudget | None = None):
    """Budget + concurrency guard for a streamed chat call (no automatic retry once tokens are flowing).

    If the stream ends without reporting usage (e.g. the client disconnected), the full reservation is
    charged, so the daily cap errs on the safe side.
    """
    budget = budget or get_budget()
    with _get_semaphore():
        rc = ReservedCall(budget, estimate, input_estimate)
        day = budget.reserve(estimate)
        try:
            yield rc
        except Exception as exc:
            charged = 0 if type(exc).__name__ == "RateLimitError" else input_estimate
            budget.release(day, estimate, rc.usage or Usage(prompt_tokens=charged))
            raise
        except GeneratorExit:
            budget.release(
                day,
                estimate,
                rc.usage or Usage(prompt_tokens=input_estimate, completion_tokens=estimate - input_estimate),
            )
            raise
        else:
            budget.release(
                day,
                estimate,
                rc.usage or Usage(prompt_tokens=input_estimate, completion_tokens=estimate - input_estimate),
            )


def guarded_call(
    estimate: int,
    call: Callable[[], Any],
    usage_of: Callable[[Any], Usage],
    *,
    budget: TokenBudget | None = None,
    retries: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    kind: str = "chat",
) -> Any:
    """Run one Azure call under the daily budget, the concurrency limit and a bounded retry policy."""
    budget = budget or get_budget()
    attempts = 1 + (settings.max_retries() if retries is None else retries)
    with _get_semaphore():
        for attempt in range(1, attempts + 1):
            day = budget.reserve(estimate)
            try:
                result = call()
            except Exception as exc:
                # Rate-limited requests aren't billed; for other failures assume the input was processed.
                charged = 0 if type(exc).__name__ == "RateLimitError" else estimate
                budget.release(
                    day,
                    estimate,
                    Usage(embedding_tokens=charged) if kind == "embedding" else Usage(prompt_tokens=charged),
                )
                if attempt < attempts and _is_retryable(exc):
                    logger.warning(
                        "ai_call_retry", extra={"kind": kind, "attempt": attempt, "error": type(exc).__name__}
                    )
                    sleep(min(8.0, 2.0 * attempt))
                    continue
                raise
            usage = usage_of(result)
            budget.release(day, estimate, usage)
            logger.info(
                "ai_call",
                extra={
                    "kind": kind,
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "embedding_tokens": usage.embedding_tokens,
                    "cost_usd": round(usage.cost_usd(), 6),
                },
            )
            return result
    raise RuntimeError("unreachable")  # pragma: no cover
