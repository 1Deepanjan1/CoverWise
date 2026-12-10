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
    """Upper bound for output tokens per chat call (answer + hidden reasoning on reasoning models)."""
    return int(config.env("AI_MAX_COMPLETION_TOKENS", "500"))


# ---- model-specific chat parameters (switch models with .env only, no code change) ----

REASONING_EFFORTS = ("minimal", "low", "medium", "high")
TOKEN_PARAMS = ("max_completion_tokens", "max_tokens")


def reasoning_effort() -> str | None:
    """Reasoning models only (gpt-5 / o-series): minimal | low | medium | high.

    Not sent unless set, because non-reasoning models such as gpt-4.1-mini don't take it.
    "none" / "off" / empty also mean "don't send".
    """
    value = (config.env("AZURE_OPENAI_REASONING_EFFORT", "") or "").strip().lower()
    if value in ("", "none", "off"):
        return None
    if value not in REASONING_EFFORTS:
        raise RuntimeError(f"AZURE_OPENAI_REASONING_EFFORT must be one of {', '.join(REASONING_EFFORTS)} or none")
    return value


def token_param() -> str:
    """Name of the output-cap parameter: max_completion_tokens (default, current API) or max_tokens (older APIs)."""
    value = (config.env("AZURE_OPENAI_TOKEN_PARAM", "max_completion_tokens") or "").strip().lower()
    if value not in TOKEN_PARAMS:
        raise RuntimeError(f"AZURE_OPENAI_TOKEN_PARAM must be one of {', '.join(TOKEN_PARAMS)}")
    return value


def temperature() -> float | None:
    """Sampling temperature 0-2 for non-reasoning models; not sent unless set (reasoning models reject it)."""
    value = config.env("AZURE_OPENAI_TEMPERATURE")
    if value is None or value.strip().lower() in ("none", "off"):
        return None
    t = float(value)
    if not 0 <= t <= 2:
        raise RuntimeError("AZURE_OPENAI_TEMPERATURE must be between 0 and 2")
    return t


def chat_options(cap: int) -> dict:
    """Model-specific request parameters for chat completions: output cap plus optional knobs."""
    options: dict = {token_param(): cap}
    effort = reasoning_effort()
    if effort:
        options["reasoning_effort"] = effort
    temp = temperature()
    if temp is not None:
        options["temperature"] = temp
    return options


def usage_db_path() -> str:
    return config.env("AI_USAGE_DB", str(config.REPO_ROOT / "data" / "ai-usage.db"))


def prices_per_million() -> dict[str, float]:
    """USD per 1M tokens, used for cost estimates. Set AI_PRICE_* when switching models.

    Defaults: gpt-4.1-mini Global Standard in South India (Azure Retail Prices API, checked 2026-12-03).
    Embeddings: text-embedding-3-small at the $0.024 portal price, which is above the official $0.020 Global.
    """
    return {
        "chat_input": float(config.env("AI_PRICE_CHAT_INPUT", "0.40")),
        "chat_cached_input": float(config.env("AI_PRICE_CHAT_CACHED_INPUT", "0.10")),
        "chat_output": float(config.env("AI_PRICE_CHAT_OUTPUT", "1.60")),
        "embedding": float(config.env("AI_PRICE_EMBEDDING", "0.024")),
    }


# ---- model identity (P6): names for reports and the embedding space; deployments stay separate settings ----


def chat_model_name() -> str:
    """The model behind AZURE_OPENAI_CHAT_DEPLOYMENT (for logs and reports only; requests use the deployment)."""
    return (config.env("AZURE_OPENAI_CHAT_MODEL", "gpt-4.1-mini") or "gpt-4.1-mini").strip()


def embedding_model_name() -> str:
    """The model behind AZURE_OPENAI_EMBEDDING_DEPLOYMENT. Part of the embedding space: changing it needs a reindex."""
    return (config.env("AZURE_OPENAI_EMBEDDING_MODEL", "text-embedding-3-small") or "text-embedding-3-small").strip()


FAKE_EMBEDDING_SPACE = f"fake:hashed-bow-v1:{EMBEDDING_DIM}"


def embedding_space() -> str:
    """Identifies which model made a vector. Vectors from different spaces must never be compared, so every chunk
    stores the space it was embedded in and vector search only looks at chunks from the current one."""
    if provider() == "fake":
        return FAKE_EMBEDDING_SPACE
    return f"azure:{embedding_model_name()}:{EMBEDDING_DIM}"


def request_timeout_seconds() -> float:
    """Per-request timeout for Azure OpenAI calls (one attempt; retries are bounded by AI_MAX_RETRIES)."""
    try:
        value = float(config.env("AZURE_OPENAI_TIMEOUT_SECONDS", "30") or 30)
    except ValueError:
        value = 30.0
    return max(5.0, min(120.0, value))


def azure_settings() -> dict:
    """Azure OpenAI settings; only read when AI_PROVIDER=azure."""
    return {
        "endpoint": config.require_env("AZURE_OPENAI_ENDPOINT"),
        "api_key": config.require_env("AZURE_OPENAI_API_KEY"),
        "api_version": config.env("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        "chat_deployment": config.require_env("AZURE_OPENAI_CHAT_DEPLOYMENT"),
        "embedding_deployment": config.require_env("AZURE_OPENAI_EMBEDDING_DEPLOYMENT"),
    }
