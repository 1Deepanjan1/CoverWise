# Build from the repository root:  docker build -f services/agent-service/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PYTHONPATH=/app/common     LANGSMITH_TRACING=false     LANGCHAIN_TRACING_V2=false     LANGGRAPH_STRICT_MSGPACK=true

WORKDIR /app/service
# Fixed uid AND gid 10001, like every other CoverWise image.
RUN groupadd --system --gid 10001 appuser && useradd --system --uid 10001 --gid 10001 appuser

COPY services/agent-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/common /app/common
COPY services/agent-service/app ./app

# No data volume: runs, review tasks and LangGraph checkpoints live in the service's own PostgreSQL database.
USER appuser
EXPOSE 8011
HEALTHCHECK --interval=10s --timeout=3s --retries=5   CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8011/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8011"]
