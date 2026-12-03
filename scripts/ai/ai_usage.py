"""Show today's Azure OpenAI token usage, estimated cost and remaining daily budget (local machine).

Usage: .venv\\Scripts\\python.exe scripts\\ai\\ai_usage.py
Reads data/ai-usage.db (or AI_USAGE_DB). Costs use AI_PRICE_* (defaults: verified South India prices).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "common"))

from coverwise_ai import settings  # noqa: E402
from coverwise_ai.usage import TokenBudget  # noqa: E402


def main() -> int:
    budget = TokenBudget(settings.usage_db_path(), settings.daily_token_limit())
    t = budget.today()
    p = settings.prices_per_million()
    print(f"AI provider        : {settings.provider()}  (fake = no Azure calls, no cost)")
    print(f"Day (UTC)          : {t['day']}")
    print(f"Daily token limit  : {t['limit']:,}")
    print(f"Used / reserved    : {t['used']:,} / {t['reserved']:,}   remaining {t['remaining']:,}")
    print(f"Calls / refused    : {t['calls']} / {t['refused']}")
    print(
        f"Chat tokens        : prompt {t['prompt_tokens']:,} (cached {t['cached_tokens']:,}), "
        f"completion {t['completion_tokens']:,}"
    )
    print(f"Embedding tokens   : {t['embedding_tokens']:,}")
    print(f"Estimated cost     : ${t['cost_usd']:.4f} USD today")
    worst = t["limit"] * p["chat_output"] / 1_000_000
    print(f"Worst case per day : ${worst:.2f} USD (whole limit spent on chat output at ${p['chat_output']}/1M)")
    print(
        f"Guards             : max {settings.max_concurrent_calls()} concurrent calls/process, "
        f"{settings.max_retries()} retry, {settings.max_completion_tokens()} completion tokens, "
        f"cap parameter {settings.token_param()}, reasoning effort {settings.reasoning_effort() or 'not sent'}, "
        f"temperature {settings.temperature() if settings.temperature() is not None else 'not sent'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
