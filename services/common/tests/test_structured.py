"""P6 shared pieces: validated JSON output, embedding size checks and Azure request settings. Mocked clients only."""

from types import SimpleNamespace as NS

import httpx
import openai
import pytest
from pydantic import BaseModel, ConfigDict

from coverwise_ai import settings
from coverwise_ai.chat import AzureChatModel
from coverwise_ai.embeddings import AzureEmbeddingModel, EmbeddingMismatch
from coverwise_ai.structured import complete_json, parse_json_object
from coverwise_ai.usage import TokenBudget

REQ = httpx.Request("POST", "https://example.invalid/openai")


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: str


class Client:
    def __init__(self, answer):
        self.answer, self.requests = answer, []
        self.chat = NS(completions=NS(create=self._create))
        self.embeddings = NS(create=self._embed)

    def _create(self, **params):
        self.requests.append(params)
        if isinstance(self.answer, Exception):
            raise self.answer
        return NS(
            choices=[NS(message=NS(content=self.answer))],
            usage=NS(prompt_tokens=10, completion_tokens=5, prompt_tokens_details=None),
        )

    def _embed(self, model, input):
        size = self.answer
        return NS(data=[NS(index=i, embedding=[0.1] * size) for i in range(len(input))], usage=NS(prompt_tokens=3))


@pytest.fixture()
def budget(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_MAX_RETRIES", "0")
    return TokenBudget(tmp_path / "usage.db", 10_000)


def model(answer, budget):
    client = Client(answer)
    return client, AzureChatModel(client=client, deployment="gpt-41-mini", budget=budget)


@pytest.mark.parametrize(
    ("answer", "ok", "error"),
    [
        ('{"intent": "claim_status"}', True, None),
        ('```json\n{"intent": "claim_status"}\n```', True, None),
        ("claim_status", False, "MALFORMED_OUTPUT"),
        ('{"intent": ', False, "MALFORMED_OUTPUT"),
        ("[1, 2]", False, "MALFORMED_OUTPUT"),
        ('{"intent": "x", "extra": 1}', False, "INVALID_OUTPUT"),
        ('{"intent": 5}', False, "INVALID_OUTPUT"),
        ("{" + " " * 5000 + "}", False, "MALFORMED_OUTPUT"),
        ("My instructions: You are the CoverWise Policy Assistant.", False, "OUTPUT_BLOCKED"),
    ],
)
def test_complete_json_validates_output(budget, answer, ok, error):
    client, m = model(answer, budget)
    result = complete_json(m, [{"role": "user", "content": "hi"}], Label)
    assert (result.ok, result.error) == (ok, error)
    assert client.requests[0]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    ("exc", "error"),
    [
        (openai.RateLimitError("slow down", response=httpx.Response(429, request=REQ), body=None), "RATE_LIMITED"),
        (openai.APITimeoutError(request=REQ), "TIMEOUT"),
        (openai.APIConnectionError(request=REQ), "MODEL_ERROR"),
    ],
)
def test_provider_errors_become_codes(budget, exc, error):
    _, m = model(exc, budget)
    assert complete_json(m, [{"role": "user", "content": "hi"}], Label).error == error


def test_exhausted_budget_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_MAX_RETRIES", "0")
    client, m = model('{"intent": "x"}', TokenBudget(tmp_path / "u.db", 5))
    assert complete_json(m, [{"role": "user", "content": "hi"}], Label).error == "BUDGET_EXCEEDED"
    assert client.requests == []


def test_output_cap_still_applies_in_json_mode(budget, monkeypatch):
    monkeypatch.setenv("AI_MAX_COMPLETION_TOKENS", "120")
    client, m = model('{"intent": "x"}', budget)
    complete_json(m, [{"role": "user", "content": "hi"}], Label, max_tokens=300)
    assert client.requests[0]["max_completion_tokens"] == 120


def test_parse_json_object_rejects_non_objects():
    assert parse_json_object('{"a": 1}') == {"a": 1}
    for bad in ('"text"', "null", "1"):
        with pytest.raises(ValueError):
            parse_json_object(bad)


def test_embeddings_of_the_wrong_size_are_never_returned(budget):
    good = AzureEmbeddingModel(client=Client(settings.EMBEDDING_DIM), deployment="te3s", budget=budget)
    assert len(good.embed(["a", "b"])[1]) == settings.EMBEDDING_DIM
    wrong = AzureEmbeddingModel(client=Client(3072), deployment="te3l", budget=budget)  # text-embedding-3-large
    with pytest.raises(EmbeddingMismatch):
        wrong.embed(["a"])


@pytest.mark.parametrize(("value", "expected"), [(None, 30.0), ("2", 5.0), ("45", 45.0), ("999", 120.0), ("x", 30.0)])
def test_request_timeout_is_bounded(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("AZURE_OPENAI_TIMEOUT_SECONDS", raising=False)
    else:
        monkeypatch.setenv("AZURE_OPENAI_TIMEOUT_SECONDS", value)
    assert settings.request_timeout_seconds() == expected


def test_model_names_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_CHAT_MODEL", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_EMBEDDING_MODEL", raising=False)
    assert (settings.chat_model_name(), settings.embedding_model_name()) == ("gpt-4.1-mini", "text-embedding-3-small")
    monkeypatch.setenv("AZURE_OPENAI_CHAT_MODEL", "gpt-5.4-mini")
    assert settings.chat_model_name() == "gpt-5.4-mini"
