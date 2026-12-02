"""Chat models: a deterministic offline fake and Azure OpenAI (streaming supported)."""

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Protocol

from . import settings
from .embeddings import tokenize
from .prompts import CONDENSE_MARKER, NO_ANSWER

Message = dict[str, str]
_DOC = re.compile(r'<document index="(\d+)"[^>]*>(.*?)</document>', re.S)
_QUESTION = re.compile(r"QUESTION:\s*(.*)\Z", re.S)
# Sentence boundary, but not after abbreviations common in Indian insurance text ("Rs. 5,000", "No. 4").
_SENTENCE = re.compile(r"(?<!\b[Rr]s\.)(?<!\bNo\.)(?<!\bDr\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+")


class ChatModel(Protocol):
    def complete(self, messages: list[Message], max_tokens: int = 700) -> str: ...

    def stream(self, messages: list[Message], max_tokens: int = 700) -> Iterator[str]: ...


class FakeChatModel:
    """Answers by quoting the most relevant sentence from the supplied documents, with a citation.

    Mimics the contract of the real prompt (cite with [n], or reply NO_ANSWER) so the whole
    pipeline, including citation validation, can be tested offline.
    """

    def complete(self, messages: list[Message], max_tokens: int = 700) -> str:
        system = messages[0]["content"] if messages else ""
        user = messages[-1]["content"] if messages else ""
        if CONDENSE_MARKER in system:
            match = _QUESTION.search(user)
            return (match.group(1) if match else user).strip()
        match = _QUESTION.search(user)
        question = set(tokenize(match.group(1) if match else user))
        best: tuple[int, str, str] | None = None
        for index, body in _DOC.findall(user):
            for sentence in _SENTENCE.split(" ".join(body.split())):
                score = len(question & set(tokenize(sentence)))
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


class AzureChatModel:
    """Azure OpenAI chat completions (e.g. gpt-5.4-mini); deployment name comes from config."""

    def __init__(self) -> None:
        from openai import AzureOpenAI

        s = settings.azure_settings()
        self._client = AzureOpenAI(api_key=s["api_key"], azure_endpoint=s["endpoint"], api_version=s["api_version"])
        self._deployment = s["chat_deployment"]

    def complete(self, messages: list[Message], max_tokens: int = 700) -> str:
        resp = self._client.chat.completions.create(
            model=self._deployment, messages=messages, max_completion_tokens=max_tokens
        )
        return (resp.choices[0].message.content or "").strip()

    def stream(self, messages: list[Message], max_tokens: int = 700) -> Iterator[str]:
        stream = self._client.chat.completions.create(
            model=self._deployment, messages=messages, max_completion_tokens=max_tokens, stream=True
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


@lru_cache(maxsize=1)
def get_chat_model() -> ChatModel:
    return AzureChatModel() if settings.provider() == "azure" else FakeChatModel()
