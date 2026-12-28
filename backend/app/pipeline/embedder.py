import asyncio
import hashlib
import os
import re
from typing import Any

import numpy as np
import structlog

MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384
TEST_EMBEDDER_ENV = "BIFROST_TEST_EMBEDDER"
CACHE_DIR_ENV = "FASTEMBED_CACHE_PATH"
THREADS_ENV = "FASTEMBED_THREADS"
DEFAULT_EMBEDDER_THREADS = 2

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "with",
        "by",
        "from",
        "as",
        "and",
        "or",
        "me",
        "my",
        "you",
        "your",
        "please",
        "can",
        "could",
        "would",
        "tell",
        "give",
        "what",
        "how",
        "does",
        "do",
        "this",
        "that",
        "it",
    }
)

logger = structlog.get_logger("bifrost.embedder")


def _normalize(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 0.0:
        return arr / norm
    return arr


def _hash_embed(text: str) -> np.ndarray:
    """Deterministic unit-test fallback embedding (enabled ONLY when BIFROST_TEST_EMBEDDER=1)."""
    vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
    lower = text.lower()
    tokens = [tok for tok in _WORD_RE.findall(lower) if tok not in _STOPWORDS]
    if not tokens:
        tokens = _WORD_RE.findall(lower) or [lower]

    for tok in tokens:
        idx = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=4).digest(), "little")
        vec[idx % EMBEDDING_DIM] += 2.0
        if len(tok) >= 4:
            for i in range(len(tok) - 3):
                gram = tok[i : i + 4]
                gidx = int.from_bytes(
                    hashlib.blake2b(gram.encode(), digest_size=4).digest(), "little"
                )
                vec[gidx % EMBEDDING_DIM] += 0.5

    return _normalize(vec)


def _load_fastembed_model(model_name: str) -> Any:
    from fastembed import TextEmbedding

    cache_dir = os.getenv(CACHE_DIR_ENV) or None
    try:
        threads = max(1, int(os.getenv(THREADS_ENV, str(DEFAULT_EMBEDDER_THREADS))))
    except ValueError:
        threads = DEFAULT_EMBEDDER_THREADS
    return TextEmbedding(model_name=model_name, cache_dir=cache_dir, threads=threads)


class EmbeddingEngine:
    """Singleton embedding wrapper running fastembed off the event loop via asyncio.to_thread."""

    def __init__(self, model: Any | None = None, *, use_test_fallback: bool = False) -> None:
        self._model = model
        self._use_test_fallback = use_test_fallback
        self.dim = EMBEDDING_DIM

    @property
    def mode(self) -> str:
        return "test_fallback" if self._use_test_fallback else "fastembed"

    @classmethod
    async def create(
        cls,
        model_name: str = MODEL_NAME,
        *,
        use_test_fallback: bool | None = None,
    ) -> "EmbeddingEngine":
        fallback = (
            os.getenv(TEST_EMBEDDER_ENV) == "1"
            if use_test_fallback is None
            else use_test_fallback
        )
        if fallback:
            logger.info("embedder_loaded", mode="test_fallback", dim=EMBEDDING_DIM)
            return cls(model=None, use_test_fallback=True)

        model = await asyncio.to_thread(_load_fastembed_model, model_name)
        logger.info("embedder_loaded", mode="fastembed", model=model_name, dim=EMBEDDING_DIM)
        return cls(model=model, use_test_fallback=False)

    def _embed_sync(self, text: str) -> np.ndarray:
        if self._use_test_fallback:
            return _hash_embed(text)
        vectors = list(self._model.embed([text]))
        return _normalize(vectors[0])

    async def embed(self, text: str) -> np.ndarray:
        return await asyncio.to_thread(self._embed_sync, text)
