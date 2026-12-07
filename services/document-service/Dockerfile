# Build from the repository root:  docker build -f services/document-service/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PYTHONPATH=/app/common

WORKDIR /app/service
# Fixed uid AND gid 10001: volume ownership (storage-init, restore.sh) is set by number.
RUN groupadd --system --gid 10001 appuser && useradd --system --uid 10001 --gid 10001 appuser

# Data volumes are mounted here (/data/blobs /data/ai-usage). Without these directories a new named volume is
# created owned by root and the service cannot write; storage-init repairs existing volumes.
RUN install -d -o 10001 -g 10001 -m 0700 /data/blobs /data/ai-usage

COPY services/document-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/common /app/common
COPY services/document-service/app ./app

USER appuser
EXPOSE 8009
HEALTHCHECK --interval=10s --timeout=3s --retries=5   CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8009/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8009"]
