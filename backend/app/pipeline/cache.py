import asyncio
import base64
import hashlib
import json
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import redis.asyncio as redis
import structlog

from app.pipeline.embedder import EmbeddingEngine

DEFAULT_CACHE_TTL_SECONDS = 3600
MAX_L2_ENTRIES_PER_TENANT = 2000
MAX_GLOBAL_L2_ENTRIES = 1000
MAX_L2_QUERY_CHARS = 1600
MIN_L2_QUERY_CHARS = 15
MIN_L2_QUERY_WORDS = 3
MAX_L2_CONVERSATION_MESSAGES = 1
DEFAULT_SIMILARITY_THRESHOLD = 1.01
MAX_BYPASS_TEMPERATURE = 0.3

# L2 semantic matching is disabled by default (> 1.0) because bi-encoder cosine
# similarity can collide on antonyms/entity swaps (e.g., enable vs. disable 2FA).
PROFILE_SIMILARITY_THRESHOLDS: dict[str, float] = {
    "eco": 1.01,
    "balanced": 1.01,
    "aggressive": 1.01,
    "quality": 1.01,
    "default": DEFAULT_SIMILARITY_THRESHOLD,
}
_NON_CACHEABLE_FINISH_REASONS = frozenset({"error", "content_filter"})

logger = structlog.get_logger("bifrost.cache")


@dataclass(frozen=True)
class CacheLookupResult:
    status: str  # "L1_EXACT" | "L2_SEMANTIC" | "MISS"
    similarity_score: float | None = None
    completion: dict[str, Any] | None = None
    model_served: str = ""
    tokens_out: int = 0
    finish_reasons: list[str] | None = None
    vector: np.ndarray | None = None


@dataclass
class _VectorEntry:
    entry_id: str
    scope_id: str
    vector: np.ndarray
    payload: dict[str, Any]
    expires_at: float


def should_bypass_cache(
    *,
    temperature: float | None = None,
    n: int | None = None,
    tools: Any = None,
    tool_choice: Any = None,
    functions: Any = None,
    function_call: Any = None,
    bypass_header: str | None = None,
) -> bool:
    if bypass_header and bypass_header.strip().lower() in {"true", "1", "yes"}:
        return True
    if temperature is not None and temperature > MAX_BYPASS_TEMPERATURE:
        return True
    if n is not None and n > 1:
        return True
    if tools or functions:
        return True
    if tool_choice is not None or function_call is not None:
        return True
    return False


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


def _has_non_text_content(messages: Sequence[dict[str, Any]]) -> bool:
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "text":
                    return True
    return False


def _compute_scope_id(
    tenant_id: str,
    model_requested: str,
    profile: str,
    messages: Sequence[dict[str, Any]],
    *,
    mode: str = "sandbox",
    route_mode: str = "auto",
    upstream_host: str = "",
    temperature: Any = None,
    top_p: Any = None,
    presence_penalty: Any = None,
    frequency_penalty: Any = None,
    max_tokens: Any = None,
    max_completion_tokens: Any = None,
    response_format: Any = None,
    stop: Any = None,
    seed: Any = None,
) -> str:
    system_parts = [
        _message_text(m) for m in messages if m.get("role") == "system"
    ]
    system_hash = hashlib.sha256(_canonical_json(system_parts).encode("utf-8")).hexdigest()
    params = {
        "temperature": temperature,
        "top_p": top_p,
        "presence_penalty": presence_penalty,
        "frequency_penalty": frequency_penalty,
        "max_tokens": max_tokens,
        "max_completion_tokens": max_completion_tokens,
        "response_format": response_format,
        "stop": stop,
        "seed": seed,
    }
    scope_tuple = [
        tenant_id,
        mode.lower(),
        upstream_host.lower(),
        model_requested,
        profile.lower(),
        system_hash,
        params,
    ]
    if (route_mode or "").strip().lower() == "pinned":
        scope_tuple.append("pinned")
    return hashlib.sha256(_canonical_json(scope_tuple).encode("utf-8")).hexdigest()


def _non_system_query_length(messages: Sequence[dict[str, Any]]) -> int:
    parts = [
        f"{m.get('role', 'user')}: {_message_text(m)}"
        for m in messages
        if m.get("role") != "system"
    ]
    return len("\n".join(parts).strip())


def _latest_user_text(messages: Sequence[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return _message_text(message).strip()
    return ""


def _l2_eligible(messages: Sequence[dict[str, Any]], query_text: str) -> bool:
    if not query_text:
        return False
    non_system = [m for m in messages if m.get("role") != "system"]
    # Never mix multi-turn history into L2 embeddings; allow L1 exact match only.
    if len(non_system) != MAX_L2_CONVERSATION_MESSAGES:
        return False
    if non_system[0].get("role") != "user":
        return False
    user_text = _latest_user_text(non_system)
    if len(user_text) < MIN_L2_QUERY_CHARS:
        return False
    if len(user_text.split()) < MIN_L2_QUERY_WORDS:
        return False
    if len(user_text) > MAX_L2_QUERY_CHARS:
        return False
    if _non_system_query_length(non_system) > MAX_L2_QUERY_CHARS:
        return False
    if _has_non_text_content(messages):
        return False
    return True


def _compute_messages_hash(messages: Sequence[dict[str, Any]]) -> str:
    return hashlib.sha256(_canonical_json(list(messages)).encode("utf-8")).hexdigest()


def _embedding_query_text(
    messages: Sequence[dict[str, Any]],
    *,
    max_chars: int = MAX_L2_QUERY_CHARS,
) -> str:
    """Build embedding query text keeping the most recent turns within `max_chars`."""
    parts = [
        f"{m.get('role', 'user')}: {_message_text(m)}"
        for m in messages
        if m.get("role") != "system"
    ]
    joined = "\n".join(parts).strip()
    if len(joined) <= max_chars:
        return joined

    kept: list[str] = []
    total = 0
    for part in reversed(parts):
        sep = 1 if kept else 0
        if kept and total + sep + len(part) > max_chars:
            break
        kept.append(part)
        total += sep + len(part)
    tail = "\n".join(reversed(kept)).strip()
    if len(tail) > max_chars:
        return tail[-max_chars:]
    return tail


def _encode_vector(vec: np.ndarray) -> str:
    return base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode("ascii")


def _decode_vector(raw: str) -> np.ndarray | None:
    arr = np.frombuffer(base64.b64decode(raw.encode("ascii")), dtype=np.float32).copy()
    if arr.size == 0 or not bool(np.isfinite(arr).all()):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 0.0 or not np.isfinite(norm):
        return None
    return arr / norm


def _is_cacheable_completion(
    completion: Any,
    finish_reasons: Sequence[str] | None = None,
) -> bool:
    if not isinstance(completion, dict):
        return False
    if completion.get("error"):
        return False
    if not _extract_completion_text(completion):
        return False
    if finish_reasons:
        if any(str(r).strip().lower() in _NON_CACHEABLE_FINISH_REASONS for r in finish_reasons):
            return False
    choices = completion.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            reason = choice.get("finish_reason")
            if isinstance(reason, str) and reason.strip().lower() in _NON_CACHEABLE_FINISH_REASONS:
                return False
    return True


def _extract_completion_text(completion: dict[str, Any]) -> str:
    choices = completion.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            return msg["content"]
    return ""


async def stream_cached_completion(
    completion: dict[str, Any],
    *,
    include_usage: bool = False,
) -> AsyncIterator[bytes]:
    """Replay a cached completion as valid OpenAI SSE chunks + data: [DONE]."""
    completion_id = f"chatcmpl-cache-{uuid.uuid4().hex[:16]}"
    created = int(time.time())
    model = completion.get("model", "")
    text = _extract_completion_text(completion)
    choices = completion.get("choices") or []
    finish_reason = (
        choices[0].get("finish_reason")
        if choices and isinstance(choices[0], dict)
        else "stop"
    ) or "stop"

    role_chunk = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": ""},
                "finish_reason": None,
            }
        ],
    }
    yield f"data: {json.dumps(role_chunk)}\n\n".encode()

    words = text.split(" ") if text else []
    for idx, word in enumerate(words):
        piece = word if idx == 0 else f" {word}"
        chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n".encode()

    stop_chunk = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}],
    }
    yield f"data: {json.dumps(stop_chunk)}\n\n".encode()

    if include_usage and isinstance(completion.get("usage"), dict):
        usage_chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [],
            "usage": completion["usage"],
        }
        yield f"data: {json.dumps(usage_chunk)}\n\n".encode()

    yield b"data: [DONE]\n\n"


class SemanticCache:
    """2-tier cache: L1 exact Redis + L2 normalized float32 cosine ring buffer with Redis sync."""

    def __init__(
        self,
        *,
        redis_client: redis.Redis | None = None,
        embedder: EmbeddingEngine | None = None,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        max_entries_per_tenant: int = MAX_L2_ENTRIES_PER_TENANT,
        max_global_entries: int = MAX_GLOBAL_L2_ENTRIES,
        thresholds: dict[str, float] | None = None,
    ) -> None:
        self._redis = redis_client
        self._embedder = embedder
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries_per_tenant
        self._max_global_entries = max_global_entries
        self._thresholds = thresholds or dict(PROFILE_SIMILARITY_THRESHOLDS)
        # Per-tenant LRU map of entry_id -> _VectorEntry, bounded globally by _global_lru.
        self._l2: dict[str, OrderedDict[str, _VectorEntry]] = {}
        self._global_lru: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._hydrated_tenants: set[str] = set()
        self._hydrate_locks: dict[str, asyncio.Lock] = {}

    def get_stats(self) -> dict[str, int]:
        return {
            "entries_in_memory": len(self._global_lru),
            "tenants_in_memory": len(self._l2),
            "max_global_entries": self._max_global_entries,
            "max_entries_per_tenant": self._max_entries,
            "ttl_seconds": self._ttl_seconds,
        }

    def set_clients(
        self,
        *,
        redis_client: redis.Redis | None = None,
        embedder: EmbeddingEngine | None = None,
    ) -> None:
        if redis_client is not None:
            self._redis = redis_client
        if embedder is not None:
            self._embedder = embedder

    def _threshold_for(self, profile: str) -> float:
        return self._thresholds.get(profile.lower(), DEFAULT_SIMILARITY_THRESHOLD)

    def _l1_key(self, scope_id: str, msg_hash: str) -> str:
        return f"bf:cache:l1:{scope_id}:{msg_hash}"

    def _l2_entry_key(self, tenant_id: str, scope_id: str, msg_hash: str) -> str:
        return f"bf:cache:l2:{tenant_id}:{scope_id}:{msg_hash}"

    def _l2_index_key(self, tenant_id: str) -> str:
        return f"bf:cache:l2:idx:{tenant_id}"

    def _put_l2_memory(self, tenant_id: str, entry: _VectorEntry) -> None:
        ring = self._l2.setdefault(tenant_id, OrderedDict())
        global_key = (tenant_id, entry.entry_id)
        ring.pop(entry.entry_id, None)
        self._global_lru.pop(global_key, None)
        ring[entry.entry_id] = entry
        ring.move_to_end(entry.entry_id)
        self._global_lru[global_key] = None
        self._global_lru.move_to_end(global_key)
        while len(ring) > self._max_entries:
            ev_id, _ = ring.popitem(last=False)
            self._global_lru.pop((tenant_id, ev_id), None)
        while len(self._global_lru) > self._max_global_entries:
            ev_tenant, ev_id = self._global_lru.popitem(last=False)[0]
            ev_ring = self._l2.get(ev_tenant)
            if ev_ring is not None:
                ev_ring.pop(ev_id, None)
                if not ev_ring:
                    self._l2.pop(ev_tenant, None)

    async def _hydrate_tenant(self, tenant_id: str) -> None:
        if tenant_id in self._hydrated_tenants or self._redis is None:
            return
        lock = self._hydrate_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            if tenant_id in self._hydrated_tenants or self._redis is None:
                return
            try:
                keys = await self._redis.zrevrange(
                    self._l2_index_key(tenant_id), 0, self._max_entries - 1
                )
                if keys:
                    raw_entries = await self._redis.mget(keys)
                    now = time.time()
                    # Iterate oldest-first so newer entries sit at the MRU tail.
                    for raw_entry in reversed(raw_entries):
                        if not raw_entry:
                            continue
                        data = json.loads(raw_entry)
                        expires_at = float(data.get("expires_at", now + self._ttl_seconds))
                        if expires_at <= now:
                            continue
                        vec = _decode_vector(data["vector"])
                        if vec is None:
                            continue
                        entry = _VectorEntry(
                            entry_id=data["entry_id"],
                            scope_id=data["scope_id"],
                            vector=vec,
                            payload=data["payload"],
                            expires_at=expires_at,
                        )
                        self._put_l2_memory(tenant_id, entry)
                self._hydrated_tenants.add(tenant_id)
            except Exception as exc:
                logger.warning("cache_l2_hydrate_failed", tenant_id=tenant_id, error=str(exc))

    async def lookup(
        self,
        *,
        tenant_id: str,
        model_requested: str,
        profile: str,
        messages: Sequence[dict[str, Any]],
        mode: str = "sandbox",
        route_mode: str = "auto",
        upstream_host: str = "",
        temperature: Any = None,
        top_p: Any = None,
        presence_penalty: Any = None,
        frequency_penalty: Any = None,
        max_tokens: Any = None,
        max_completion_tokens: Any = None,
        response_format: Any = None,
        stop: Any = None,
        seed: Any = None,
    ) -> CacheLookupResult:
        scope_id = _compute_scope_id(
            tenant_id,
            model_requested,
            profile,
            messages,
            mode=mode,
            route_mode=route_mode,
            upstream_host=upstream_host,
            temperature=temperature,
            top_p=top_p,
            presence_penalty=presence_penalty,
            frequency_penalty=frequency_penalty,
            max_tokens=max_tokens,
            max_completion_tokens=max_completion_tokens,
            response_format=response_format,
            stop=stop,
            seed=seed,
        )
        msg_hash = _compute_messages_hash(messages)

        # Tier 1: Exact Redis match.
        if self._redis is not None:
            try:
                raw_l1 = await self._redis.get(self._l1_key(scope_id, msg_hash))
                if raw_l1:
                    payload = json.loads(raw_l1)
                    return CacheLookupResult(
                        status="L1_EXACT",
                        similarity_score=1.0,
                        completion=payload["completion"],
                        model_served=payload.get("model_served", model_requested),
                        tokens_out=int(payload.get("tokens_out", 0)),
                        finish_reasons=payload.get("finish_reasons", ["stop"]),
                    )
            except Exception as exc:
                logger.warning("cache_l1_lookup_failed", tenant_id=tenant_id, error=str(exc))

        # Tier 2: Semantic cosine similarity against tenant's normalized float32 ring buffer.
        threshold = self._threshold_for(profile)
        if self._embedder is None or threshold > 1.0:
            return CacheLookupResult(status="MISS")

        query_text = _embedding_query_text(messages)
        if not _l2_eligible(messages, query_text):
            return CacheLookupResult(status="MISS")

        await self._hydrate_tenant(tenant_id)
        ring = self._l2.get(tenant_id)
        if not ring:
            return CacheLookupResult(status="MISS")

        now = time.time()
        expired_ids = [eid for eid, item in ring.items() if item.expires_at <= now]
        for eid in expired_ids:
            ring.pop(eid, None)
            self._global_lru.pop((tenant_id, eid), None)

        candidates = [item for item in ring.values() if item.scope_id == scope_id]
        if not candidates:
            return CacheLookupResult(status="MISS")

        try:
            query_vec = await self._embedder.embed(query_text)
        except Exception as exc:
            logger.warning("cache_l2_embed_failed", tenant_id=tenant_id, error=str(exc))
            return CacheLookupResult(status="MISS")

        query_vec = np.asarray(query_vec, dtype=np.float32)
        if query_vec.size == 0 or not bool(np.isfinite(query_vec).all()):
            logger.warning("cache_l2_invalid_vector", tenant_id=tenant_id)
            return CacheLookupResult(status="MISS")
        q_norm = float(np.linalg.norm(query_vec))
        if q_norm <= 0.0 or not np.isfinite(q_norm):
            return CacheLookupResult(status="MISS")
        query_vec = query_vec / q_norm

        candidates = [
            item
            for item in candidates
            if item.vector.shape == query_vec.shape and bool(np.isfinite(item.vector).all())
        ]
        if not candidates:
            return CacheLookupResult(status="MISS", vector=query_vec)

        matrix = np.stack([item.vector for item in candidates], axis=0)
        sims = matrix @ query_vec
        if not bool(np.isfinite(sims).all()):
            return CacheLookupResult(status="MISS", vector=query_vec)
        best_idx = int(np.argmax(sims))
        best_sim = float(sims[best_idx])

        if best_sim >= threshold:
            matched = candidates[best_idx]
            active_ring = self._l2.get(tenant_id)
            if active_ring is not None and matched.entry_id in active_ring:
                active_ring.move_to_end(matched.entry_id)
            global_key = (tenant_id, matched.entry_id)
            if global_key in self._global_lru:
                self._global_lru.move_to_end(global_key)
            payload = matched.payload
            return CacheLookupResult(
                status="L2_SEMANTIC",
                similarity_score=round(best_sim, 6),
                completion=payload["completion"],
                model_served=payload.get("model_served", model_requested),
                tokens_out=int(payload.get("tokens_out", 0)),
                finish_reasons=payload.get("finish_reasons", ["stop"]),
            )

        return CacheLookupResult(status="MISS", vector=query_vec)

    async def store(
        self,
        *,
        tenant_id: str,
        model_requested: str,
        profile: str,
        messages: Sequence[dict[str, Any]],
        completion: dict[str, Any],
        model_served: str,
        tokens_out: int,
        finish_reasons: list[str] | None = None,
        mode: str = "sandbox",
        route_mode: str = "auto",
        upstream_host: str = "",
        temperature: Any = None,
        top_p: Any = None,
        presence_penalty: Any = None,
        frequency_penalty: Any = None,
        max_tokens: Any = None,
        max_completion_tokens: Any = None,
        response_format: Any = None,
        stop: Any = None,
        seed: Any = None,
        vector: np.ndarray | None = None,
    ) -> None:
        if not _is_cacheable_completion(completion, finish_reasons):
            return

        scope_id = _compute_scope_id(
            tenant_id,
            model_requested,
            profile,
            messages,
            mode=mode,
            route_mode=route_mode,
            upstream_host=upstream_host,
            temperature=temperature,
            top_p=top_p,
            presence_penalty=presence_penalty,
            frequency_penalty=frequency_penalty,
            max_tokens=max_tokens,
            max_completion_tokens=max_completion_tokens,
            response_format=response_format,
            stop=stop,
            seed=seed,
        )
        msg_hash = _compute_messages_hash(messages)
        payload = {
            "completion": completion,
            "model_served": model_served,
            "tokens_out": tokens_out,
            "finish_reasons": finish_reasons or ["stop"],
        }

        # Tier 1: Persist exact entry in Redis with TTL.
        if self._redis is not None:
            try:
                await self._redis.set(
                    self._l1_key(scope_id, msg_hash),
                    json.dumps(payload),
                    ex=self._ttl_seconds,
                )
            except Exception as exc:
                logger.warning("cache_l1_store_failed", tenant_id=tenant_id, error=str(exc))

        # Tier 2: Embed off event loop (unless reused from miss), save in memory + Redis ZSET.
        if self._embedder is None or self._threshold_for(profile) > 1.0:
            return

        query_text = _embedding_query_text(messages)
        if not _l2_eligible(messages, query_text):
            return

        if vector is not None:
            vec = vector
        else:
            try:
                vec = await self._embedder.embed(query_text)
            except Exception as exc:
                logger.warning("cache_l2_embed_failed", tenant_id=tenant_id, error=str(exc))
                return

        vec = np.asarray(vec, dtype=np.float32)
        if vec.size == 0 or not bool(np.isfinite(vec).all()):
            logger.warning("cache_l2_invalid_vector", tenant_id=tenant_id)
            return
        v_norm = float(np.linalg.norm(vec))
        if v_norm <= 0.0 or not np.isfinite(v_norm):
            return
        vec = vec / v_norm

        now = time.time()
        expires_at = now + self._ttl_seconds
        entry = _VectorEntry(
            entry_id=f"{scope_id}:{msg_hash}",
            scope_id=scope_id,
            vector=vec,
            payload=payload,
            expires_at=expires_at,
        )
        self._put_l2_memory(tenant_id, entry)

        if self._redis is not None:
            try:
                entry_key = self._l2_entry_key(tenant_id, scope_id, msg_hash)
                idx_key = self._l2_index_key(tenant_id)
                serialized = json.dumps(
                    {
                        "entry_id": entry.entry_id,
                        "scope_id": scope_id,
                        "vector": _encode_vector(vec),
                        "payload": payload,
                        "expires_at": expires_at,
                    }
                )
                await self._redis.set(entry_key, serialized, ex=self._ttl_seconds)
                await self._redis.zadd(idx_key, {entry_key: now})
                await self._redis.zremrangebyrank(idx_key, 0, -(self._max_entries + 1))
                await self._redis.expire(idx_key, self._ttl_seconds)
            except Exception as exc:
                logger.warning("cache_l2_store_failed", tenant_id=tenant_id, error=str(exc))
