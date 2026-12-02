"""Embedding models: a deterministic offline fake and Azure OpenAI."""

import hashlib
import re
from functools import lru_cache
from typing import Protocol

import numpy as np

from . import settings

_WORD = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an and are as at be by can do does for from has have how i if in is it its my of on or our that the this "
    "to under was what when where which who will with you your me am any there their than then also".split()
)


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens with stopwords removed and a light plural/suffix strip."""
    tokens = []
    for w in _WORD.findall(text.lower()):
        if w in STOPWORDS:
            continue
        for suffix in ("ies", "es", "s"):
            if len(w) > 4 and w.endswith(suffix):
                w = w[: -len(suffix)] + ("y" if suffix == "ies" else "")
                break
        tokens.append(w)
    return tokens


class EmbeddingModel(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeEmbeddingModel:
    """Hashed bag-of-words vectors: deterministic, offline, and similar texts get similar vectors.

    Good enough to exercise retrieval code and ranking in tests; not a semantic model.
    """

    dim = settings.EMBEDDING_DIM

    def _vector(self, text: str) -> list[float]:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = tokenize(text)
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
        for feat in features:
            digest = hashlib.sha1(feat.encode()).digest()  # noqa: S324 - hashing for bucketing, not security
            idx = int.from_bytes(digest[:4], "little") % self.dim
            vec[idx] += 1.0 if digest[4] & 1 else -1.0
        norm = float(np.linalg.norm(vec))
        if norm == 0.0:
            vec[0] = 1.0
            norm = 1.0
        return (vec / norm).tolist()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


class AzureEmbeddingModel:
    """Azure OpenAI embeddings (text-embedding-3-small by default), batched."""

    dim = settings.EMBEDDING_DIM
    BATCH = 64

    def __init__(self) -> None:
        from openai import AzureOpenAI

        s = settings.azure_settings()
        self._client = AzureOpenAI(api_key=s["api_key"], azure_endpoint=s["endpoint"], api_version=s["api_version"])
        self._deployment = s["embedding_deployment"]

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            resp = self._client.embeddings.create(model=self._deployment, input=texts[i : i + self.BATCH])
            vectors.extend(item.embedding for item in sorted(resp.data, key=lambda d: d.index))
        return vectors


@lru_cache(maxsize=1)
def get_embedding_model() -> EmbeddingModel:
    return AzureEmbeddingModel() if settings.provider() == "azure" else FakeEmbeddingModel()
