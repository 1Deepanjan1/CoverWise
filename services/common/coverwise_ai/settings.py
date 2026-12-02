"""AI configuration from environment variables (never hardcode keys)."""

from coverwise_common import config

EMBEDDING_DIM = 1536  # text-embedding-3-small; fake embeddings use the same size


def provider() -> str:
    value = (config.env("AI_PROVIDER", "fake") or "fake").lower()
    if value not in ("fake", "azure"):
        raise RuntimeError("AI_PROVIDER must be 'fake' or 'azure'")
    return value


# ---- cost guards (apply to Azure calls; fake providers cost nothing) ----


def daily_token_limit() -> int:
    """Hard cap on tokens per UTC day across all services on this machine (chat + embeddings)."""
    return int(config.env("AI_DAILY_TOKEN_LIMIT", "100000"))


def max_concurrent_calls() -> int:
    """Simultaneous Azure calls allowed per service process."""
    return max(1, int(config.env("AI_MAX_CONCURRENT_CALLS", "2")))


def max_retries() -> int:
    """Extra attempts after a rate-limit/timeout/5xx error. Each attempt reserves its own budget."""
    return max(0, int(config.env("AI_MAX_RETRIES", "1")))


def max_completion_tokens() -> int:
    """Upper bound for answer + hidden reasoning tokens per chat call."""
    return int(config.env("AI_MAX_COMPLETION_TOKENS", "500"))


def reasoning_effort() -> str | None:
    """gpt-5 family reasoning effort (minimal | low | medium | high). "none" = don't send the parameter."""
    value = (config.env("AZURE_OPENAI_REASONING_EFFORT", "low") or "low").strip().lower()
    return None if value in ("none", "off") else value


def usage_db_path() -> str:
    return config.env("AI_USAGE_DB", str(config.REPO_ROOT / "data" / "ai-usage.db"))


def prices_per_million() -> dict[str, float]:
    """USD per 1M tokens, defaults = South India prices verified 2026-12-02 (chat Global, embeddings Data Zone)."""
    return {
        "chat_input": float(config.env("AI_PRICE_CHAT_INPUT", "0.75")),
        "chat_cached_input": float(config.env("AI_PRICE_CHAT_CACHED_INPUT", "0.08")),
        "chat_output": float(config.env("AI_PRICE_CHAT_OUTPUT", "4.50")),
        "embedding": float(config.env("AI_PRICE_EMBEDDING", "0.024")),
    }


def azure_settings() -> dict:
    """Azure OpenAI settings; only read when AI_PROVIDER=azure."""
    return {
        "endpoint": config.require_env("AZURE_OPENAI_ENDPOINT"),
        "api_key": config.require_env("AZURE_OPENAI_API_KEY"),
        "api_version": config.env("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        "chat_deployment": config.require_env("AZURE_OPENAI_CHAT_DEPLOYMENT"),
        "embedding_deployment": config.require_env("AZURE_OPENAI_EMBEDDING_DEPLOYMENT"),
    }
