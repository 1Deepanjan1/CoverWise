# Build from the repository root:  docker build -f services/rag-service/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PYTHONPATH=/app/common

WORKDIR /app/service
RUN useradd --system --uid 10001 appuser

COPY services/rag-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/common /app/common
COPY services/rag-service/app ./app

USER appuser
EXPOSE 8010
HEALTHCHECK --interval=10s --timeout=3s --retries=5   CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
