from coverwise_common.http import call_service

INDEX_TIMEOUT = 120.0  # embedding a large document can take longer than the default 5 s


def index_chunks(payload: dict, request_id: str | None = None) -> dict:
    return call_service("POST", "rag", "/internal/chunks", json=payload, request_id=request_id, timeout=INDEX_TIMEOUT)


def deactivate_document(document_id: int, request_id: str | None = None) -> None:
    call_service("POST", "rag", f"/internal/documents/{document_id}/deactivate", request_id=request_id)


def index_status(request_id: str | None = None) -> dict:
    return call_service("GET", "rag", "/internal/index/status", request_id=request_id)
