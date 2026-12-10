"""Chat models: a deterministic offline fake and Azure OpenAI (streaming supported)."""

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Protocol

from . import settings
from .embeddings import tokenize
from .prompts import CONDENSE_MARKER, NO_ANSWER
from .usage import Usage, estimate_messages, guarded_call, reserved_call

Message = dict[str, str]
_DOC = re.compile(r'<document index="(\d+)" title="([^"]*)"[^>]*>(.*?)</document>', re.S)
_QUESTION = re.compile(r"QUESTION:\s*(.*)\Z", re.S)
# Sentence boundary, but not after abbreviations common in Indian insurance text ("Rs. 5,000", "No. 4").
_SENTENCE = re.compile(r"(?<!\b[Rr]s\.)(?<!\bNo\.)(?<!\bDr\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+")


class ChatModel(Protocol):
    def complete(self, messages: list[Message], max_tokens: int = 700, json_mode: bool = False) -> str: ...

    def stream(self, messages: list[Message], max_tokens: int = 700) -> Iterator[str]: ...


class FakeChatModel:
    """Answers by quoting the most relevant sentence from the supplied documents, with a citation.

    Mimics the contract of the real prompt (cite with [n], or reply NO_ANSWER) so the whole
    pipeline, including citation validation, can be tested offline.
    """

    def complete(self, messages: list[Message], max_tokens: int = 700, json_mode: bool = False) -> str:
        system = messages[0]["content"] if messages else ""
        user = messages[-1]["content"] if messages else ""
        if CONDENSE_MARKER in system:
            match = _QUESTION.search(user)
            return (match.group(1) if match else user).strip()
        match = _QUESTION.search(user)
        question = set(tokenize(match.group(1) if match else user))
        best: tuple[int, str, str] | None = None
        for index, title, body in _DOC.findall(user):
            # The plan name in the question says which document to use, not which sentence answers it.
            wanted = question - set(tokenize(title))
            for sentence in _SENTENCE.split(" ".join(body.split())):
                score = len(wanted & set(tokenize(sentence)))
                if score and (best is None or score > best[0]):
                    best = (score, index, sentence.strip())
        if best is None:
            return NO_ANSWER
        _, index, sentence = best
        return f"According to the policy documents, {sentence.rstrip('.')} [{index}]."

    def stream(self, messages: list[Message], max_tokens: int = 700) -> Iterator[str]:
        words = self.complete(messages, max_tokens).split(" ")
        for i, word in enumerate(words):
            yield word if i == 0 else " " + word


def _usage_from(raw) -> Usage:
    if raw is None:
        return Usage()
    details = getattr(raw, "prompt_tokens_details", None)
    return Usage(
        prompt_tokens=getattr(raw, "prompt_tokens", 0) or 0,
        cached_tokens=(getattr(details, "cached_tokens", 0) or 0) if details else 0,
        completion_tokens=getattr(raw, "completion_tokens", 0) or 0,
    )


class AzureChatModel:
    """Azure OpenAI chat completions under the daily token budget. Any chat deployment works, e.g.
    gpt-4.1-mini (default plan) or a reasoning model such as gpt-5.4-mini.

    Output is always capped by AI_MAX_COMPLETION_TOKENS. Model-specific parameters come from .env only
    (settings.chat_options): the output-cap parameter name, and reasoning effort / temperature only when set.
    """

    def __init__(self, client=None, deployment: str | None = None, budget=None) -> None:
        if client is None:
            from openai import AzureOpenAI

            s = settings.azure_settings()
            client = AzureOpenAI(
                api_key=s["api_key"],
                azure_endpoint=s["endpoint"],
                api_version=s["api_version"],
                max_retries=0,  # retries are done by guarded_call so every attempt is counted against the budget
                timeout=settings.request_timeout_seconds(),
            )
            deployment = deployment or s["chat_deployment"]
        self._client = client
        self._deployment = deployment
        self._budget = budget

    def _params(self, messages: list[Message], max_tokens: int, json_mode: bool = False) -> tuple[dict, int, int]:
        cap = min(max_tokens, settings.max_completion_tokens())
        params = {"model": self._deployment, "messages": messages, **settings.chat_options(cap)}
        if json_mode:  # JSON mode (gpt-4.1-mini, API 2024-10-21): the reply is one JSON object, still validated after
            params["response_format"] = {"type": "json_object"}
        input_estimate = estimate_messages(messages)
        return params, input_estimate, input_estimate + cap

    def complete(self, messages: list[Message], max_tokens: int = 700, json_mode: bool = False) -> str:
        params, _, estimate = self._params(messages, max_tokens, json_mode)
        resp = guarded_call(
            estimate,
            lambda: self._client.chat.completions.create(**params),
            lambda r: _usage_from(getattr(r, "usage", None)),
            budget=self._budget,
            kind="chat",
        )
        return (resp.choices[0].message.content or "").strip()

    def stream(self, messages: list[Message], max_tokens: int = 700) -> Iterator[str]:
        params, input_estimate, estimate = self._params(messages, max_tokens)
        with reserved_call(estimate, input_estimate, budget=self._budget) as rc:
            stream = self._client.chat.completions.create(**params, stream=True, stream_options={"include_usage": True})
            for chunk in stream:
                if getattr(chunk, "usage", None):
                    rc.usage = _usage_from(chunk.usage)
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content


@lru_cache(maxsize=1)
def get_chat_model() -> ChatModel:
    return AzureChatModel() if settings.provider() == "azure" else FakeChatModel()
