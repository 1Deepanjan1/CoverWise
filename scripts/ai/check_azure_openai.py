"""Check the Azure OpenAI configuration in .env with two tiny calls (costs a fraction of a cent).

Prints the endpoint host, API version, deployment names, latency, token usage and embedding size.
Never prints the API key. Exit codes: 0 ok, 1 call failed, 2 not configured.

Usage: .venv\\Scripts\\python.exe scripts\\ai\\check_azure_openai.py
"""

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "services" / "common"))

from coverwise_ai import settings  # noqa: E402  (same model parameters as the services)

REQUIRED = [
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_CHAT_DEPLOYMENT",
    "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
]
EXPECTED_DIM = 1536


def describe(exc: Exception) -> str:
    """Error type, HTTP status and message from the SDK (contains no key)."""
    return f"{type(exc).__name__} {getattr(exc, 'status_code', '')} {getattr(exc, 'message', exc)}"


def main() -> int:
    missing = [k for k in REQUIRED if not os.getenv(k)]
    if missing:
        print(f"Not configured. Missing in .env: {', '.join(missing)}")
        return 2
    from openai import APIStatusError, AzureOpenAI, OpenAIError

    endpoint = os.environ["AZURE_OPENAI_ENDPOINT"]
    version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
    chat_dep = os.environ["AZURE_OPENAI_CHAT_DEPLOYMENT"]
    emb_dep = os.environ["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"]
    print(f"Endpoint host : {urlparse(endpoint).hostname}")
    print(f"API version   : {version}")
    print(f"Deployments   : chat={chat_dep}  embeddings={emb_dep}")
    print(f"AI_PROVIDER   : {os.getenv('AI_PROVIDER', 'fake')} (must be 'azure' for the services to use Azure)")
    # Reasoning models spend hidden tokens before answering, so they need a larger cap for the one-word reply.
    try:
        options = settings.chat_options(200 if settings.reasoning_effort() else 20)
    except (RuntimeError, ValueError) as exc:
        print(f"Invalid model settings in .env: {exc}")
        return 2
    print(f"Chat options  : {options}  (same as the services send)")
    client = AzureOpenAI(api_key=os.environ["AZURE_OPENAI_API_KEY"], azure_endpoint=endpoint, api_version=version)
    ok = True

    try:
        t = time.perf_counter()
        emb = client.embeddings.create(model=emb_dep, input=["CoverWise connectivity test"])
        dim = len(emb.data[0].embedding)
        print(
            f"\n[embeddings] OK in {(time.perf_counter() - t) * 1000:.0f} ms, dimensions={dim}, "
            f"tokens={emb.usage.prompt_tokens}"
        )
        if dim != EXPECTED_DIM:
            ok = False
            print(
                f"  WARNING: expected {EXPECTED_DIM} dimensions (text-embedding-3-small); the index uses vector(1536)."
            )
    except (APIStatusError, OpenAIError) as exc:
        ok = False
        print(f"\n[embeddings] FAILED: {describe(exc)}")

    try:
        t = time.perf_counter()
        resp = client.chat.completions.create(
            model=chat_dep,
            messages=[{"role": "user", "content": "Reply with the single word OK."}],
            **options,
        )
        usage = resp.usage
        print(
            f"[chat]       OK in {(time.perf_counter() - t) * 1000:.0f} ms, model={resp.model}, "
            f"finish={resp.choices[0].finish_reason}, reply={(resp.choices[0].message.content or '').strip()[:40]!r}"
        )
        print(f"             tokens: prompt={usage.prompt_tokens} completion={usage.completion_tokens}")
    except (APIStatusError, OpenAIError) as exc:
        ok = False
        print(f"[chat]       FAILED: {describe(exc)}")
        print("  Tips: 'unsupported parameter reasoning_effort/temperature' -> set it to none for this model;")
        print("  'max_completion_tokens' rejected -> AZURE_OPENAI_TOKEN_PARAM=max_tokens or a newer API version")
        print("  (copy the api-version from the deployment's code sample in the Foundry portal).")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
