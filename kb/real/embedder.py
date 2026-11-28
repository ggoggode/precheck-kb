"""Embedder implementations (port: kb.ports.Embedder).

FakeEmbedder is deterministic and needs no network or API key, for tests and local runs.
It hashes character n-grams into a fixed-size vector (feature hashing), so texts that share
words land closer together than unrelated texts. Similarity is lexical only, not semantic.
OpenAIEmbedder calls the embeddings REST endpoint with httpx (no SDK dependency).
make_embedder() reads EMBED_MODEL / EMBED_DIM / OPENAI_API_KEY; EMBED_MODEL=fake-* → FakeEmbedder.
"""
import hashlib
import math
import os
import time
from collections.abc import Sequence

import httpx

NGRAM_SIZES = (2, 3)


class FakeEmbedder:
    def __init__(self, dim: int):
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim
        # distinct model key so fake vectors never mix with real ones in chunk_embeddings
        self.model = f"fake-ngram-{dim}"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        normalized = " ".join(text.lower().split())
        for n in NGRAM_SIZES:
            for i in range(len(normalized) - n + 1):
                gram = normalized[i:i + n]
                if gram.isspace():
                    continue
                digest = hashlib.blake2b(gram.encode(), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dim
                sign = 1.0 if digest[4] & 1 else -1.0
                vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:  # empty / too-short text: fixed unit vector, never NaN
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]


class OpenAIEmbedder:
    URL = "https://api.openai.com/v1/embeddings"

    def __init__(self, model: str, dim: int, api_key: str, client: httpx.Client | None = None,
                 batch_size: int = 64, retries: int = 4):
        self.model, self.dim = model, dim
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=60)
        self.batch_size, self.retries = batch_size, retries

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            out += self._call(list(texts[i:i + self.batch_size]))
        return out

    def _call(self, batch: list[str]) -> list[list[float]]:
        body: dict = {"model": self.model, "input": batch}
        if self.model.startswith("text-embedding-3"):
            body["dimensions"] = self.dim
        for attempt in range(self.retries + 1):
            try:
                resp = self._client.post(self.URL, json=body, headers=self._headers)
            except httpx.TransportError as e:  # 연결 끊김·시간 초과: 상태 코드 오류처럼 다시 보낸다
                if attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"embeddings API connection failed: {type(e).__name__}: {e}") from e
            if resp.status_code in (429, 500, 502, 503) and attempt < self.retries:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code != 200:
                raise RuntimeError(f"embeddings API {resp.status_code}: {resp.text[:200]}")
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            vecs = [d["embedding"] for d in data]
            if any(len(v) != self.dim for v in vecs):
                raise RuntimeError(f"embedding dim {len(vecs[0])} != EMBED_DIM {self.dim}")
            return vecs
        raise RuntimeError("unreachable")


def make_embedder():
    model = os.environ.get("EMBED_MODEL", "text-embedding-3-small")
    dim = int(os.environ.get("EMBED_DIM", "1536"))
    if model.startswith("fake"):
        return FakeEmbedder(dim)
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY is not set (or use EMBED_MODEL=fake-ngram for local runs)")
    return OpenAIEmbedder(model, dim, key)
