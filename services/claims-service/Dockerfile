# Build from the repository root:  docker build -f services/claims-service/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PYTHONPATH=/app/common

WORKDIR /app/service
# Fixed uid AND gid 10001: volume ownership (storage-init, restore.sh) is set by number.
RUN groupadd --system --gid 10001 appuser && useradd --system --uid 10001 --gid 10001 appuser
# Local OCR (Tesseract, Apache-2.0) for claim document checks; no cloud service, no cost.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
# Claim documents live on a named volume mounted here. A new volume copies this owner and mode;
# storage-init (docker-compose.yml) repairs volumes that already exist.
RUN install -d -o 10001 -g 10001 -m 0700 /data/claim-documents

COPY services/claims-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/common /app/common
COPY services/claims-service/app ./app

USER appuser
EXPOSE 8007
HEALTHCHECK --interval=10s --timeout=3s --retries=5   CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8007/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8007"]
