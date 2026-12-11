"""Agent-service settings (environment only; see .env.example)."""

from pathlib import Path

from coverwise_common import config


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(config.env(name, str(default)) or default)
    except ValueError:
        return default
    return max(low, min(high, value))


def max_steps() -> int:
    """Graph nodes per run (planner rounds, tool rounds, hand-offs)."""
    return _int("AGENT_MAX_STEPS", 40, 5, 200)


def max_tool_calls() -> int:
    return _int("AGENT_MAX_TOOL_CALLS", 12, 1, 100)


def max_model_calls() -> int:
    """Model-assisted classify/plan calls per run (P6; only used with AI_PROVIDER=azure). 0 turns them off."""
    return _int("AGENT_MAX_MODEL_CALLS", 6, 0, 20)


def support_memory_days() -> int:
    """P7: how long Ask CoverWise remembers a customer's conversations (retrieval and cleanup)."""
    return _int("SUPPORT_MEMORY_DAYS", 90, 1, 3650)


def run_timeout_seconds() -> int:
    return _int("AGENT_RUN_TIMEOUT_SECONDS", 120, 5, 900)


def tool_timeout_seconds() -> float:
    return float(_int("AGENT_TOOL_TIMEOUT_SECONDS", 10, 1, 60))


def database_url() -> str:
    return config.database_url("agent")


def checkpoint_target() -> str:
    """Where LangGraph checkpoints live: the service's PostgreSQL database in containers, else a SQLite file."""
    url = database_url()
    if url.startswith("postgresql"):
        return url.replace("postgresql+psycopg://", "postgresql://", 1)
    path = config.env("AGENT_CHECKPOINT_DB")
    if not path:
        data_dir = Path(config.env("DATA_DIR", str(config.REPO_ROOT / "data")))
        data_dir.mkdir(parents=True, exist_ok=True)
        path = str(data_dir / "agent-checkpoints.db")
    return path
