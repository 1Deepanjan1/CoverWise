"""CoverWise agent-service. Safety defaults are set here, before any LangGraph module is imported."""

import os

# LangGraph pulls in LangSmith as a dependency. Tracing would send run data to an external service, so it stays off
# unless someone deliberately enables it (they must not: AGENT.md security rules).
os.environ.setdefault("LANGSMITH_TRACING", "false")
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")
# Checkpoints hold plain JSON values only; refuse to deserialise any other (unregistered) Python type from them.
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
