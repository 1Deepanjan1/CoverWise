"""AI configuration from environment variables (never hardcode keys)."""

from coverwise_common import config

EMBEDDING_DIM = 1536  # text-embedding-3-small; fake embeddings use the same size


def provider() -> str:
    value = (config.env("AI_PROVIDER", "fake") or "fake").lower()
    if value not in ("fake", "azure"):
        raise RuntimeError("AI_PROVIDER must be 'fake' or 'azure'")
    return value


def azure_settings() -> dict:
    """Azure OpenAI settings; only read when AI_PROVIDER=azure."""
    return {
        "endpoint": config.require_env("AZURE_OPENAI_ENDPOINT"),
        "api_key": config.require_env("AZURE_OPENAI_API_KEY"),
        "api_version": config.env("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        "chat_deployment": config.require_env("AZURE_OPENAI_CHAT_DEPLOYMENT"),
        "embedding_deployment": config.require_env("AZURE_OPENAI_EMBEDDING_DEPLOYMENT"),
    }
