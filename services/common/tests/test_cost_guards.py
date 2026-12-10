"""Offline tests for the Azure cost guards (fake clients; no network, no Azure)."""

import threading
import time
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from coverwise_ai import usage as usage_mod
from coverwise_ai.chat import AzureChatModel
from coverwise_ai.embeddings import AzureEmbeddingModel
from coverwise_ai.settings import EMBEDDING_DIM
from coverwise_ai.usage import BudgetExceeded, TokenBudget, Usage, guarded_call


class RateLimitError(Exception):  # same class name as the openai SDK error
    pass


class APITimeoutError(Exception):
    pass


MODEL_VARS = (
    "AZURE_OPENAI_REASONING_EFFORT",
    "AZURE_OPENAI_TOKEN_PARAM",
    "AZURE_OPENAI_TEMPERATURE",
    "AI_MAX_COMPLETION_TOKENS",
    "AI_PRICE_CHAT_INPUT",
    "AI_PRICE_CHAT_CACHED_INPUT",
    "AI_PRICE_CHAT_OUTPUT",
    "AI_PRICE_EMBEDDING",
)


@pytest.fixture(autouse=True)
def default_model_settings(monkeypatch):
    """Tests use the code defaults, never values from a developer's local .env."""
    for name in MODEL_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def budget(tmp_path):
    return TokenBudget(tmp_path / "usage.db", daily_limit=1000)


def chat_resp(text="Answer [1].", prompt=100, completion=50, cached=0):
    return NS(
        choices=[NS(message=NS(content=text))],
        usage=NS(prompt_tokens=prompt, completion_tokens=completion, prompt_tokens_details=NS(cached_tokens=cached)),
    )


class FakeClient:
    def __init__(self, responses=None):
        self.calls = []
        self.responses = list(responses or [])
        self.chat = NS(completions=NS(create=self._chat))
        self.embeddings = NS(create=self._embed)

    def _next(self):
        item = self.responses.pop(0) if self.responses else chat_resp()
        if isinstance(item, Exception):
            raise item
        return item

    def _chat(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("stream"):
            return iter(self._next())
        return self._next()

    def _embed(self, model, input):
        self.calls.append({"model": model, "n": len(input)})
        return NS(
            data=[NS(index=i, embedding=[0.0] * EMBEDDING_DIM) for i in range(len(input))],
            usage=NS(prompt_tokens=len(input) * 5),
        )


# ---------------------------------------------------------------- budget core


def test_reserve_release_and_refusal(budget):
    day = budget.reserve(600)
    assert budget.today()["reserved"] == 600
    with pytest.raises(BudgetExceeded):
        budget.reserve(500)  # 600 reserved + 500 > 1000
    budget.release(day, 600, Usage(prompt_tokens=300, completion_tokens=100))
    t = budget.today()
    assert (t["used"], t["reserved"], t["calls"], t["refused"], t["remaining"]) == (400, 0, 1, 1, 600)


def test_concurrent_reservations_never_exceed_limit(budget):
    results = []
    barrier = threading.Barrier(25)

    def worker():
        barrier.wait()
        try:
            budget.reserve(100)
            results.append("ok")
        except BudgetExceeded:
            results.append("refused")

    threads = [threading.Thread(target=worker) for _ in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 10 and results.count("refused") == 15
    assert budget.today()["reserved"] == 1000


def test_budget_is_shared_between_processes_via_the_same_file(tmp_path):
    a = TokenBudget(tmp_path / "shared.db", daily_limit=500)  # e.g. rag-service
    b = TokenBudget(tmp_path / "shared.db", daily_limit=500)  # e.g. document-service
    day = a.reserve(300)
    a.release(day, 300, Usage(embedding_tokens=300))
    with pytest.raises(BudgetExceeded):
        b.reserve(250)
    b.reserve(200)


def test_new_utc_day_resets_the_budget(tmp_path):
    now = {"t": datetime(2026, 12, 2, 23, 59, tzinfo=UTC)}
    b = TokenBudget(tmp_path / "d.db", daily_limit=100, clock=lambda: now["t"])
    b.release(b.reserve(100), 100, Usage(prompt_tokens=100))
    with pytest.raises(BudgetExceeded):
        b.reserve(1)
    now["t"] = datetime(2026, 12, 3, 0, 1, tzinfo=UTC)
    b.reserve(50)


def test_cost_estimate_uses_verified_prices():
    u = Usage(prompt_tokens=1_000_000, cached_tokens=200_000, completion_tokens=100_000, embedding_tokens=1_000_000)
    # gpt-4.1-mini Global: 0.8M uncached * 0.40 + 0.2M cached * 0.10 + 0.1M out * 1.60 + 1M emb * 0.024
    assert round(u.cost_usd(), 4) == round(0.32 + 0.02 + 0.16 + 0.024, 4)


def test_prices_can_be_overridden_when_switching_models(monkeypatch):
    for name, value in (
        ("AI_PRICE_CHAT_INPUT", "0.75"),
        ("AI_PRICE_CHAT_CACHED_INPUT", "0.08"),
        ("AI_PRICE_CHAT_OUTPUT", "4.50"),
    ):
        monkeypatch.setenv(name, value)
    u = Usage(prompt_tokens=1_000_000, completion_tokens=100_000)
    assert round(u.cost_usd(), 4) == round(0.75 + 0.45, 4)


# ---------------------------------------------------------------- retries


def test_rate_limited_attempt_is_free_and_retried_once(budget):
    sleeps = []
    calls = iter([RateLimitError("429"), chat_resp(prompt=80, completion=20)])

    def call():
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    guarded_call(
        300,
        call,
        lambda r: Usage(prompt_tokens=80, completion_tokens=20),
        budget=budget,
        retries=1,
        sleep=sleeps.append,
    )
    t = budget.today()
    assert t["used"] == 100 and t["reserved"] == 0 and t["calls"] == 2 and len(sleeps) == 1


def test_timeouts_are_charged_their_input_estimate_and_retries_reserve_again(tmp_path):
    b = TokenBudget(tmp_path / "r.db", daily_limit=500)

    def always_timeout():
        raise APITimeoutError("timeout")

    with pytest.raises(BudgetExceeded):  # 1st attempt charged 300 → 2nd attempt can't reserve 300 more
        guarded_call(300, always_timeout, lambda r: Usage(), budget=b, retries=1, sleep=lambda s: None)
    assert b.today()["used"] == 300 and b.today()["reserved"] == 0


def test_non_retryable_errors_are_not_retried(budget):
    attempts = []

    def bad():
        attempts.append(1)
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        guarded_call(100, bad, lambda r: Usage(), budget=budget, retries=3, sleep=lambda s: None)
    assert len(attempts) == 1


def test_concurrency_is_limited_per_process(budget, monkeypatch):
    monkeypatch.setenv("AI_MAX_CONCURRENT_CALLS", "1")
    monkeypatch.setattr(usage_mod, "_semaphore", None)
    active, peak = [0], [0]
    lock = threading.Lock()

    def call():
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return "ok"

    threads = [
        threading.Thread(
            target=lambda: guarded_call(10, call, lambda r: Usage(prompt_tokens=10), budget=budget, retries=0)
        )
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1
    monkeypatch.setattr(usage_mod, "_semaphore", None)


# ---------------------------------------------------------------- Azure providers with fake clients


def test_chat_defaults_suit_non_reasoning_models_and_record_usage(budget):
    client = FakeClient([chat_resp(prompt=120, completion=40, cached=20)])
    model = AzureChatModel(client=client, deployment="gpt-41-mini", budget=budget)
    assert model.complete([{"role": "user", "content": "hello"}], max_tokens=700) == "Answer [1]."
    sent = client.calls[0]
    assert sent["max_completion_tokens"] == 500 and sent["model"] == "gpt-41-mini"
    assert "reasoning_effort" not in sent and "temperature" not in sent and "max_tokens" not in sent
    t = budget.today()
    assert t["prompt_tokens"] == 120 and t["cached_tokens"] == 20 and t["completion_tokens"] == 40
    assert t["cost_usd"] > 0


def test_chat_is_refused_before_any_azure_call_when_budget_is_spent(tmp_path):
    b = TokenBudget(tmp_path / "x.db", daily_limit=100)
    client = FakeClient()
    with pytest.raises(BudgetExceeded):
        AzureChatModel(client=client, deployment="d", budget=b).complete([{"role": "user", "content": "x" * 400}])
    assert client.calls == []


def test_reasoning_model_settings_from_env_only(budget, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_REASONING_EFFORT", "LOW")
    client = FakeClient()
    AzureChatModel(client=client, deployment="gpt-54-mini", budget=budget).complete([{"role": "user", "content": "hi"}])
    assert client.calls[0]["reasoning_effort"] == "low" and "temperature" not in client.calls[0]


@pytest.mark.parametrize("value", ["none", "off", ""])
def test_reasoning_effort_can_be_disabled(budget, monkeypatch, value):
    monkeypatch.setenv("AZURE_OPENAI_REASONING_EFFORT", value)
    client = FakeClient()
    AzureChatModel(client=client, deployment="d", budget=budget).complete([{"role": "user", "content": "hi"}])
    assert "reasoning_effort" not in client.calls[0]


def test_temperature_and_legacy_token_param_are_opt_in(budget, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_TEMPERATURE", "0.2")
    monkeypatch.setenv("AZURE_OPENAI_TOKEN_PARAM", "max_tokens")
    client = FakeClient()
    AzureChatModel(client=client, deployment="d", budget=budget).complete([{"role": "user", "content": "hi"}], 900)
    sent = client.calls[0]
    assert sent["temperature"] == 0.2 and sent["max_tokens"] == 500 and "max_completion_tokens" not in sent


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AZURE_OPENAI_REASONING_EFFORT", "extreme"),
        ("AZURE_OPENAI_TOKEN_PARAM", "max_output"),
        ("AZURE_OPENAI_TEMPERATURE", "3"),
    ],
)
def test_invalid_model_settings_fail_before_any_azure_call(budget, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    client = FakeClient()
    with pytest.raises(RuntimeError):
        AzureChatModel(client=client, deployment="d", budget=budget).complete([{"role": "user", "content": "hi"}])
    assert client.calls == [] and budget.today()["reserved"] == 0


def _chunks(texts, final_usage):
    out = [NS(choices=[NS(delta=NS(content=t))], usage=None) for t in texts]
    out.append(NS(choices=[], usage=final_usage))
    return out


def test_stream_records_reported_usage(budget):
    client = FakeClient(
        [_chunks(["Hel", "lo"], NS(prompt_tokens=50, completion_tokens=10, prompt_tokens_details=None))]
    )
    model = AzureChatModel(client=client, deployment="d", budget=budget)
    assert "".join(model.stream([{"role": "user", "content": "hi"}])) == "Hello"
    assert client.calls[0]["stream_options"] == {"include_usage": True}
    t = budget.today()
    assert (t["used"], t["reserved"]) == (60, 0)


def test_abandoned_stream_is_charged_its_full_reservation(budget):
    client = FakeClient([_chunks(["a", "b", "c"], None)])
    gen = AzureChatModel(client=client, deployment="d", budget=budget).stream([{"role": "user", "content": "hi"}])
    next(gen)
    gen.close()  # client disconnected mid-answer
    t = budget.today()
    assert t["reserved"] == 0 and t["used"] > 500  # input estimate + 500 completion cap


def test_embeddings_are_batched_and_counted(budget):
    client = FakeClient()
    model = AzureEmbeddingModel(client=client, deployment="text-embedding-3-small", budget=budget)
    vectors = model.embed([f"chunk {i}" for i in range(130)])
    assert len(vectors) == 130 and [c["n"] for c in client.calls] == [64, 64, 2]
    assert budget.today()["embedding_tokens"] == 130 * 5
