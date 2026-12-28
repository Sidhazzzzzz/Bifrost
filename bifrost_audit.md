
## `docker-compose.yml`
```yaml
services:
  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
      args:
        INSTALL_DEV: "true"
    ports:
      - "8000:8000"
    volumes:
      - ./backend/app:/app/app
      - ./backend/tests:/app/tests:ro
    environment:
      ENV: ${ENV:-production}
      DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-bifrost}:${POSTGRES_PASSWORD:-bifrost}@postgres:5432/${POSTGRES_DB:-bifrost}
      REDIS_URL: redis://redis:6379/0
      SANDBOX_MODE: ${SANDBOX_MODE:-true}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      CORS_ORIGINS: ${CORS_ORIGINS:-["http://localhost:3000","http://localhost:5173"]}
    depends_on:
      redis:
        condition: service_healthy
      postgres:
        condition: service_healthy
    healthcheck:
      test:
        [
          "CMD",
          "python",
          "-c",
          "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)",
        ]
      interval: 15s
      timeout: 5s
      retries: 3
      start_period: 15s
    restart: unless-stopped

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--appendonly", "yes"]
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 5
    restart: unless-stopped

  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-bifrost}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-bifrost}
      POSTGRES_DB: ${POSTGRES_DB:-bifrost}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER:-bifrost} -d $${POSTGRES_DB:-bifrost}"]
      interval: 5s
      timeout: 5s
      retries: 5
    restart: unless-stopped

volumes:
  redis_data:
  postgres_data:

```

## `backend\Dockerfile`
```dockerfile
FROM python:3.12-slim AS builder

ARG INSTALL_DEV=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml ./
# Install dependencies in a cached layer before copying application source.
RUN mkdir -p app && touch app/__init__.py && \
    pip install --upgrade pip && \
    if [ "$INSTALL_DEV" = "true" ]; then pip install ".[dev]"; else pip install .; fi && \
    pip uninstall --yes bifrost-backend && \
    rm -rf app

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --gid 10001 bifrost && \
    useradd --uid 10001 --gid bifrost --create-home --shell /usr/sbin/nologin bifrost

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=bifrost:bifrost pyproject.toml ./
COPY --chown=bifrost:bifrost app ./app

USER bifrost

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

```

## `backend\pyproject.toml`
```toml
[build-system]
requires = ["setuptools>=75.0"]
build-backend = "setuptools.build_meta"

[project]
name = "bifrost-backend"
version = "2.0.0"
description = "Bifrost v2 OpenAI-compatible LLM routing, semantic caching, and token-reduction gateway"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.168.0",
    "uvicorn[standard]",
    "pydantic>=2.0",
    "pydantic-settings",
    "httpx[http2]",
    "tiktoken",
    "structlog",
    "redis",
    "sqlalchemy[asyncio]",
    "asyncpg",
    "aiosqlite",
    "fastembed>=0.10.0",
    "onnxruntime",
]

[project.optional-dependencies]
dev = [
    "openai",
    "pytest",
    "pytest-asyncio",
    "ruff",
]

[tool.setuptools.packages.find]
include = ["app*"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
pythonpath = ["."]
testpaths = ["tests"]

[tool.ruff]
target-version = "py312"
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B"]

```

## `backend\app\config.py`
```python
import json
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENV: str = "development"
    DATABASE_URL: str = "sqlite+aiosqlite:///./bifrost.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    SANDBOX_MODE: bool = True
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value

```

## `backend\app\db\models.py`
```python
import hashlib
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid.uuid4())


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_virtual_key() -> tuple[str, str, str]:
    """Return (raw_key, key_prefix, key_hash) in format bf_live_<8-char>_<32-char>."""
    prefix = secrets.token_hex(4)
    secret = secrets.token_hex(16)
    raw_key = f"bf_live_{prefix}_{secret}"
    key_prefix = f"bf_live_{prefix}"
    return raw_key, key_prefix, hash_api_key(raw_key)


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    daily_budget_usd: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    rpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    daily_budget_usd: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RequestLog(Base):
    __tablename__ = "request_logs"

    trace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, default=_utcnow
    )
    profile: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    cache_status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_requested: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    model_served: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tokens_in_orig: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_in_sent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_baseline_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cost_actual_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    overhead_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ttft_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    redaction_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stage_timings_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    diff_payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class DailyUsage(Base):
    __tablename__ = "daily_usage"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[str] = mapped_column(String(10), primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_saved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_saved_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cost_spent_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

```

## `backend\app\db\session.py`
```python
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.models import Base, Tenant

SANDBOX_TENANT_ID = "sandbox"
SANDBOX_TENANT_NAME = "Sandbox"
DEFAULT_DAILY_BUDGET_USD = 5.0


def create_engine(database_url: str) -> AsyncEngine:
    engine = create_async_engine(database_url, pool_pre_ping=True)
    if database_url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _configure_sqlite(dbapi_connection: object, _connection_record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(engine: AsyncEngine, *, sandbox_mode: bool = False) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    if sandbox_mode:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            existing = await session.get(Tenant, SANDBOX_TENANT_ID)
            if existing is None:
                session.add(
                    Tenant(
                        id=SANDBOX_TENANT_ID,
                        name=SANDBOX_TENANT_NAME,
                        daily_budget_usd=DEFAULT_DAILY_BUDGET_USD,
                    )
                )
                await session.commit()

```

## `backend\app\main.py`
```python
import asyncio
import logging
import sys
from collections.abc import AsyncIterator, MutableMapping
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis
import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db.session import create_engine, create_session_factory, init_db
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.guard import BodySizeLimitMiddleware
from app.pipeline.upstream import CircuitBreakerRegistry, create_http_client
from app.routes.proxy import BIFROST_EXPOSED_HEADERS
from app.routes.proxy import router as proxy_router

HEALTH_CHECK_TIMEOUT_SECONDS = 2.0
_SENSITIVE_HEADER_KEYS = frozenset({"x-provider-key", "authorization"})


def _scrub_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if str(k).lower() in _SENSITIVE_HEADER_KEYS else _scrub_value(v)
            for k, v in value.items()
        }
    return value


def _scrub_sensitive_headers(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if key.lower() in _SENSITIVE_HEADER_KEYS:
            event_dict[key] = "[REDACTED]"
        elif isinstance(event_dict[key], dict):
            event_dict[key] = _scrub_value(event_dict[key])
    return event_dict


def configure_logging(log_level: str) -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _scrub_sensitive_headers,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )


async def _check_redis(client: redis.Redis | None, logger: structlog.stdlib.BoundLogger) -> str:
    if client is None:
        return "error"
    try:
        pong = await asyncio.wait_for(client.ping(), timeout=HEALTH_CHECK_TIMEOUT_SECONDS)
        return "ok" if pong else "error"
    except Exception as exc:
        logger.warning("readiness_check_failed", component="redis", error=str(exc))
        return "error"


async def _check_db(engine: AsyncEngine | None, logger: structlog.stdlib.BoundLogger) -> str:
    if engine is None:
        return "error"
    try:

        async def _ping() -> None:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=HEALTH_CHECK_TIMEOUT_SECONDS)
        return "ok"
    except Exception as exc:
        logger.warning("readiness_check_failed", component="db", error=str(exc))
        return "error"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    configure_logging(cfg.LOG_LEVEL)
    logger = structlog.get_logger("bifrost")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.redis = redis.from_url(
            cfg.REDIS_URL,
            socket_connect_timeout=HEALTH_CHECK_TIMEOUT_SECONDS,
            socket_timeout=HEALTH_CHECK_TIMEOUT_SECONDS,
            decode_responses=True,
        )
        app.state.db_engine = create_engine(cfg.DATABASE_URL)
        app.state.session_factory = create_session_factory(app.state.db_engine)
        app.state.http_client = create_http_client()
        app.state.circuit_breakers = CircuitBreakerRegistry()
        app.state.embedder = await EmbeddingEngine.create()
        app.state.cache = SemanticCache(
            redis_client=app.state.redis,
            embedder=app.state.embedder,
        )
        await init_db(app.state.db_engine, sandbox_mode=cfg.SANDBOX_MODE)
        logger.info("startup", env=cfg.ENV, sandbox_mode=cfg.SANDBOX_MODE)
        try:
            yield
        finally:
            await app.state.http_client.aclose()
            await app.state.redis.aclose()
            await app.state.db_engine.dispose()
            logger.info("shutdown", env=cfg.ENV)

    app = FastAPI(title="Bifrost v2", version="2.0.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.circuit_breakers = CircuitBreakerRegistry()

    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=BIFROST_EXPOSED_HEADERS,
    )

    app.include_router(proxy_router)

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def health_ready(request: Request) -> JSONResponse:
        redis_status, db_status = await asyncio.gather(
            _check_redis(getattr(request.app.state, "redis", None), logger),
            _check_db(getattr(request.app.state, "db_engine", None), logger),
        )
        if redis_status == "ok" and db_status == "ok":
            return JSONResponse(
                status_code=200,
                content={"status": "ready", "redis": "ok", "db": "ok"},
            )
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "redis": redis_status, "db": db_status},
        )

    return app


app = create_app()

```

## `backend\app\pipeline\cache.py`
```python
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
DEFAULT_SIMILARITY_THRESHOLD = 0.92
MAX_BYPASS_TEMPERATURE = 0.3

PROFILE_SIMILARITY_THRESHOLDS: dict[str, float] = {
    "eco": 0.88,
    "balanced": 0.92,
    "aggressive": 0.88,
    "quality": 0.95,
    "default": DEFAULT_SIMILARITY_THRESHOLD,
}

logger = structlog.get_logger("bifrost.cache")


@dataclass(frozen=True)
class CacheLookupResult:
    status: str  # "L1_EXACT" | "L2_SEMANTIC" | "MISS"
    similarity_score: float | None = None
    completion: dict[str, Any] | None = None
    model_served: str = ""
    tokens_out: int = 0
    finish_reasons: list[str] | None = None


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
    bypass_header: str | None = None,
) -> bool:
    if bypass_header and bypass_header.strip().lower() in {"true", "1", "yes"}:
        return True
    if temperature is not None and temperature > MAX_BYPASS_TEMPERATURE:
        return True
    if n is not None and n > 1:
        return True
    if tools:
        return True
    if tool_choice is not None:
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


def _compute_scope_id(
    tenant_id: str,
    model_requested: str,
    profile: str,
    messages: Sequence[dict[str, Any]],
) -> str:
    system_parts = [
        _message_text(m) for m in messages if m.get("role") == "system"
    ]
    system_hash = hashlib.sha256(_canonical_json(system_parts).encode("utf-8")).hexdigest()
    scope_tuple = [tenant_id, model_requested, profile.lower(), system_hash]
    return hashlib.sha256(_canonical_json(scope_tuple).encode("utf-8")).hexdigest()


def _compute_messages_hash(messages: Sequence[dict[str, Any]]) -> str:
    return hashlib.sha256(_canonical_json(list(messages)).encode("utf-8")).hexdigest()


def _embedding_query_text(messages: Sequence[dict[str, Any]]) -> str:
    parts = [
        f"{m.get('role', 'user')}: {_message_text(m)}"
        for m in messages
        if m.get("role") != "system"
    ]
    return "\n".join(parts).strip()


def _encode_vector(vec: np.ndarray) -> str:
    return base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode("ascii")


def _decode_vector(raw: str) -> np.ndarray:
    arr = np.frombuffer(base64.b64decode(raw.encode("ascii")), dtype=np.float32).copy()
    norm = float(np.linalg.norm(arr))
    return arr / norm if norm > 0.0 else arr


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
        thresholds: dict[str, float] | None = None,
    ) -> None:
        self._redis = redis_client
        self._embedder = embedder
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries_per_tenant
        self._thresholds = thresholds or dict(PROFILE_SIMILARITY_THRESHOLDS)
        # Per-tenant LRU map of entry_id -> _VectorEntry.
        self._l2: dict[str, OrderedDict[str, _VectorEntry]] = {}
        self._hydrated_tenants: set[str] = set()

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
        if entry.entry_id in ring:
            ring.pop(entry.entry_id)
        ring[entry.entry_id] = entry
        ring.move_to_end(entry.entry_id)
        while len(ring) > self._max_entries:
            ring.popitem(last=False)

    async def _hydrate_tenant(self, tenant_id: str) -> None:
        if tenant_id in self._hydrated_tenants or self._redis is None:
            return
        self._hydrated_tenants.add(tenant_id)
        try:
            keys = await self._redis.lrange(
                self._l2_index_key(tenant_id), 0, self._max_entries - 1
            )
            if not keys:
                return
            now = time.time()
            # Iterate oldest-first so newer entries sit at the MRU tail.
            for raw_key in reversed(keys):
                raw_entry = await self._redis.get(raw_key)
                if not raw_entry:
                    continue
                data = json.loads(raw_entry)
                expires_at = float(data.get("expires_at", now + self._ttl_seconds))
                if expires_at <= now:
                    continue
                entry = _VectorEntry(
                    entry_id=data["entry_id"],
                    scope_id=data["scope_id"],
                    vector=_decode_vector(data["vector"]),
                    payload=data["payload"],
                    expires_at=expires_at,
                )
                self._put_l2_memory(tenant_id, entry)
        except Exception as exc:
            logger.warning("cache_l2_hydrate_failed", tenant_id=tenant_id, error=str(exc))

    async def lookup(
        self,
        *,
        tenant_id: str,
        model_requested: str,
        profile: str,
        messages: Sequence[dict[str, Any]],
    ) -> CacheLookupResult:
        scope_id = _compute_scope_id(tenant_id, model_requested, profile, messages)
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
        if self._embedder is None:
            return CacheLookupResult(status="MISS")

        await self._hydrate_tenant(tenant_id)
        ring = self._l2.get(tenant_id)
        if not ring:
            return CacheLookupResult(status="MISS")

        now = time.time()
        expired_ids = [eid for eid, item in ring.items() if item.expires_at <= now]
        for eid in expired_ids:
            ring.pop(eid, None)

        candidates = [item for item in ring.values() if item.scope_id == scope_id]
        if not candidates:
            return CacheLookupResult(status="MISS")

        query_text = _embedding_query_text(messages)
        if not query_text:
            return CacheLookupResult(status="MISS")

        query_vec = await self._embedder.embed(query_text)
        matrix = np.stack([item.vector for item in candidates], axis=0)
        sims = matrix @ query_vec
        best_idx = int(np.argmax(sims))
        best_sim = float(sims[best_idx])

        threshold = self._threshold_for(profile)
        if best_sim >= threshold:
            matched = candidates[best_idx]
            ring.move_to_end(matched.entry_id)
            payload = matched.payload
            return CacheLookupResult(
                status="L2_SEMANTIC",
                similarity_score=round(best_sim, 6),
                completion=payload["completion"],
                model_served=payload.get("model_served", model_requested),
                tokens_out=int(payload.get("tokens_out", 0)),
                finish_reasons=payload.get("finish_reasons", ["stop"]),
            )

        return CacheLookupResult(status="MISS")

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
    ) -> None:
        if not _extract_completion_text(completion):
            return

        scope_id = _compute_scope_id(tenant_id, model_requested, profile, messages)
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

        # Tier 2: Embed off event loop, save to in-memory LRU ring buffer + persist to Redis.
        if self._embedder is None:
            return

        query_text = _embedding_query_text(messages)
        if not query_text:
            return

        try:
            vec = await self._embedder.embed(query_text)
        except Exception as exc:
            logger.warning("cache_l2_embed_failed", tenant_id=tenant_id, error=str(exc))
            return

        expires_at = time.time() + self._ttl_seconds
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
                await self._redis.lpush(idx_key, entry_key)
                await self._redis.ltrim(idx_key, 0, self._max_entries - 1)
                await self._redis.expire(idx_key, self._ttl_seconds)
            except Exception as exc:
                logger.warning("cache_l2_store_failed", tenant_id=tenant_id, error=str(exc))

```

## `backend\app\pipeline\compressor.py`
```python
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.pipeline.pricing import count_messages_tokens, count_tokens

ACTIVE_WINDOW_TURNS = 6
LONG_USER_TOKEN_THRESHOLD = 120
PREVIEW_CHARS = 240

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_URL_RE = re.compile(r"https?://[^\s<>)\"']+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

# Deterministic boilerplate and verbose phrase rewrites that preserve meaning.
_PHRASE_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)^(?:hello|hi|hey)(?:\s+there)?[,!.\s]+"
            r"(?:i\s+hope\s+(?:you\s+are\s+doing|this\s+finds\s+you)\s+well[.!\s]*)?"
        ),
        "",
    ),
    (re.compile(r"(?i)^good\s+(?:morning|afternoon|evening)[,!.\s]+"), ""),
    (re.compile(r"(?i)\bi\s+hope\s+(?:you\s+are\s+doing|this\s+finds\s+you)\s+well[.!\s]*"), ""),
    (
        re.compile(
            r"(?i)\b(?:thank\s+you(?:\s+so\s+much|\s+very\s+much)?\s+in\s+advance|"
            r"thanks\s+in\s+advance)(?:\s+for\s+your\s+(?:help|time|assistance))?[.!\s]*"
        ),
        "",
    ),
    (
        re.compile(
            r"(?i)\bplease\s+let\s+me\s+know\s+if\s+you\s+(?:need|have)\s+"
            r"(?:anything\s+else|any\s+questions)[.!\s]*"
        ),
        "",
    ),
    (re.compile(r"(?i)\bin\s+order\s+to\b"), "to"),
    (re.compile(r"(?i)\bdue\s+to\s+the\s+fact\s+that\b"), "because"),
    (re.compile(r"(?i)\bat\s+this\s+point\s+in\s+time\b"), "now"),
    (re.compile(r"(?i)\bfor\s+the\s+purpose\s+of\b"), "for"),
    (re.compile(r"(?i)\bin\s+the\s+event\s+that\b"), "if"),
    (re.compile(r"(?i)\bplease\s+note\s+that\s+"), ""),
    (re.compile(r"(?i)\bas\s+a\s+matter\s+of\s+fact,?\s*"), ""),
)

# Low-information filler terms pruned only on long user turns (>120 tokens)
# in balanced / aggressive profiles.
_FILLER_RE = re.compile(
    r"(?i)\b(?:"
    r"actually|basically|literally|honestly|really|very|quite|somewhat|"
    r"kind\s+of|sort\s+of|pretty\s+much|you\s+know|i\s+mean|"
    r"to\s+be\s+honest|if\s+you\s+don't\s+mind|could\s+you\s+please|"
    r"would\s+you\s+kindly|please\s+be\s+aware\s+that"
    r")\b,?\s*"
)

_AGGRESSIVE_FILLER_RE = re.compile(
    r"(?i)\b(?:"
    r"just|simply|obviously|clearly|essentially|generally\s+speaking|"
    r"that\s+being\s+said|in\s+other\s+words|as\s+you\s+may\s+know|"
    r"it\s+is\s+important\s+to\s+note\s+that"
    r")\b,?\s*"
)


@dataclass(frozen=True)
class CompressionResult:
    messages: list[dict[str, Any]]
    tokens_in_orig: int
    tokens_in_sent: int
    tokens_saved: int
    diff_payload: dict[str, Any]


def _extract_json_spans(text: str) -> list[tuple[int, int]]:
    """Find balanced top-level {...} and [...] substrings that parse as valid JSON."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch not in "{[":
            i += 1
            continue
        open_ch = ch
        close_ch = "}" if ch == "{" else "]"
        depth = 0
        in_str = False
        escape = False
        j = i
        while j < n:
            c = text[j]
            if in_str:
                if escape:
                    escape = False
                elif c == "\\":
                    escape = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                    if depth == 0:
                        candidate = text[i : j + 1]
                        if len(candidate) >= 2 and (":" in candidate or "," in candidate):
                            try:
                                parsed = json.loads(candidate)
                                if isinstance(parsed, (dict, list)):
                                    spans.append((i, j + 1))
                                    i = j + 1
                                    break
                            except ValueError:
                                pass
                        break
            j += 1
        else:
            i += 1
            continue
        if not spans or spans[-1][1] != i:
            i += 1
    return spans


def _shield_segments(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Replace fenced code blocks, URLs, and valid JSON payloads with immutable tokens."""
    shields: list[tuple[str, str]] = []
    prefix = "__BFSHIELD_"
    while prefix in text:
        prefix += "X_"

    def _add(raw: str) -> str:
        token = f"{prefix}{len(shields)}__"
        shields.append((token, raw))
        return token

    # 1. Fenced code blocks first so internal URLs/JSON remain byte-identical inside the block.
    work = _FENCED_CODE_RE.sub(lambda m: _add(m.group(0)), text)

    # 2. Valid JSON payloads.
    json_spans = _extract_json_spans(work)
    if json_spans:
        parts: list[str] = []
        cursor = 0
        for start, end in json_spans:
            parts.append(work[cursor:start])
            parts.append(_add(work[start:end]))
            cursor = end
        parts.append(work[cursor:])
        work = "".join(parts)

    # 3. URLs.
    work = _URL_RE.sub(lambda m: _add(m.group(0)), work)
    return work, shields


def _restore_shields(text: str, shields: Sequence[tuple[str, str]]) -> str:
    result = text
    for token, raw in reversed(shields):
        result = result.replace(token, raw)
    return result


def _collapse_whitespace(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).rstrip(" \t") for line in normalized.split("\n")]
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def _compress_text(text: str, *, role: str, profile: str, orig_tokens: int) -> str:
    if not text:
        return text
    if role == "system" and profile != "aggressive":
        return text

    work, shields = _shield_segments(text)

    # Pass 1: Whitespace collapse.
    work = _collapse_whitespace(work)

    # Pass 2: Redundant boilerplate greetings & filler phrases.
    for pattern, replacement in _PHRASE_REWRITES:
        work = pattern.sub(replacement, work)

    # Pass 3: Low-information filler words in long user turns (>120 tokens).
    if role == "user" and orig_tokens > LONG_USER_TOKEN_THRESHOLD and profile in {
        "balanced",
        "eco",
        "aggressive",
    }:
        work = _FILLER_RE.sub("", work)
        if profile == "aggressive":
            work = _AGGRESSIVE_FILLER_RE.sub("", work)
    elif role == "system" and profile == "aggressive":
        work = _AGGRESSIVE_FILLER_RE.sub("", work)

    # Re-collapse whitespace introduced by removals, then restore protected segments verbatim.
    work = _collapse_whitespace(work)
    restored = _restore_shields(work, shields)
    return restored


def _dedupe_old_turns(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove repeated non-system turns older than ACTIVE_WINDOW_TURNS, keeping latest copy."""
    non_system_indices = [idx for idx, m in enumerate(messages) if m.get("role") != "system"]
    if len(non_system_indices) <= ACTIVE_WINDOW_TURNS:
        return messages

    older_indices = set(non_system_indices[:-ACTIVE_WINDOW_TURNS])
    seen: set[str] = set()
    keep = [True] * len(messages)

    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") == "system":
            continue
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        sig = f"{msg.get('role')}:{_collapse_whitespace(content).lower()}"
        if idx in older_indices and sig in seen:
            keep[idx] = False
        else:
            seen.add(sig)

    return [msg for idx, msg in enumerate(messages) if keep[idx]]


def _preview_text(messages: Sequence[dict[str, Any]]) -> str:
    parts: list[str] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str) and content:
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text")
                    if isinstance(txt, str) and txt:
                        parts.append(txt)
    joined = " | ".join(parts)
    if len(joined) > PREVIEW_CHARS:
        return f"{joined[:PREVIEW_CHARS]}..."
    return joined


def compress_messages(
    messages: Sequence[dict[str, Any]],
    profile: str = "balanced",
    *,
    model: str | None = None,
) -> CompressionResult:
    """Deterministically compress prompt messages while preserving code, JSON, and URLs."""
    norm_profile = (profile or "balanced").lower()
    if norm_profile not in {"quality", "eco", "balanced", "aggressive"}:
        norm_profile = "balanced"

    orig_list = [dict(m) for m in messages]
    tokens_in_orig = count_messages_tokens(orig_list, model)
    orig_preview = _preview_text(orig_list)

    deduped = _dedupe_old_turns(orig_list)
    compressed_list: list[dict[str, Any]] = []

    for msg in deduped:
        role = str(msg.get("role", ""))
        content = msg.get("content")
        new_msg = dict(msg)
        if isinstance(content, str):
            orig_msg_tokens = count_tokens(content, model)
            candidate = _compress_text(
                content, role=role, profile=norm_profile, orig_tokens=orig_msg_tokens
            )
            if candidate and count_tokens(candidate, model) < orig_msg_tokens:
                new_msg["content"] = candidate
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text")
                    if isinstance(txt, str):
                        orig_part_tokens = count_tokens(txt, model)
                        candidate = _compress_text(
                            txt, role=role, profile=norm_profile, orig_tokens=orig_part_tokens
                        )
                        if candidate and count_tokens(candidate, model) < orig_part_tokens:
                            new_part = dict(part)
                            new_part["text"] = candidate
                            new_parts.append(new_part)
                            continue
                new_parts.append(part)
            new_msg["content"] = new_parts
        compressed_list.append(new_msg)

    tokens_in_sent = count_messages_tokens(compressed_list, model)
    if tokens_in_sent >= tokens_in_orig:
        compressed_list = orig_list
        tokens_in_sent = tokens_in_orig

    tokens_saved = max(0, tokens_in_orig - tokens_in_sent)
    ratio = round(tokens_in_sent / tokens_in_orig, 4) if tokens_in_orig > 0 else 1.0
    comp_preview = _preview_text(compressed_list)

    return CompressionResult(
        messages=compressed_list,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        tokens_saved=tokens_saved,
        diff_payload={
            "original_preview": orig_preview,
            "compressed_preview": comp_preview,
            "tokens_orig": tokens_in_orig,
            "tokens_sent": tokens_in_sent,
            "ratio": ratio,
        },
    )

```

## `backend\app\pipeline\embedder.py`
```python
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

    return TextEmbedding(model_name=model_name)


class EmbeddingEngine:
    """Singleton embedding wrapper running fastembed off the event loop via asyncio.to_thread."""

    def __init__(self, model: Any | None = None, *, use_test_fallback: bool = False) -> None:
        self._model = model
        self._use_test_fallback = use_test_fallback
        self.dim = EMBEDDING_DIM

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

```

## `backend\app\pipeline\guard.py`
```python
import asyncio
import ipaddress
import json
import math
import secrets
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import redis.asyncio as redis
import structlog
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.db.models import ApiKey, DailyUsage, Tenant, hash_api_key
from app.db.session import DEFAULT_DAILY_BUDGET_USD, SANDBOX_TENANT_ID

MAX_BODY_SIZE_BYTES = 2 * 1024 * 1024
DEFAULT_RPM_WINDOW_SECONDS = 60
SANDBOX_TOKEN = "bf_sandbox"
DEFAULT_SANDBOX_RPM = 60

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
)

# Atomic sliding-window RPM limiter returning {allowed (0|1), count, retry_after_s}.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ms - window_ms)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after_ms = window_ms
    if #oldest >= 2 then
        retry_after_ms = math.max(1000, window_ms - (now_ms - tonumber(oldest[2])))
    end
    return {0, count, math.ceil(retry_after_ms / 1000)}
end
redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms + 1000)
return {1, count + 1, 0}
"""

logger = structlog.get_logger("bifrost.guard")


@dataclass(frozen=True)
class AuthContext:
    tenant_id: str
    key_id: str | None
    rpm_limit: int
    daily_budget_usd: float
    is_sandbox: bool = False


class BodySizeLimitMiddleware:
    """Pure ASGI middleware rejecting requests whose body exceeds max_bytes with 413."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_SIZE_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    @staticmethod
    async def _send_json(send: Send, status: int, detail: str) -> None:
        payload = json.dumps({"detail": detail}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        cl_values = [
            value for name, value in scope.get("headers", []) if name == b"content-length"
        ]
        if cl_values:
            try:
                parsed_lengths = {int(value) for value in cl_values}
            except ValueError:
                await self._send_json(send, 400, "Invalid Content-Length header")
                return
            if len(parsed_lengths) != 1:
                await self._send_json(send, 400, "Conflicting Content-Length headers")
                return
            content_length = next(iter(parsed_lengths))
            if content_length < 0:
                await self._send_json(send, 400, "Invalid Content-Length header")
                return
            if content_length > self.max_bytes:
                await self._send_json(send, 413, "Request body exceeds maximum size of 2 MB")
                return

        if scope.get("method") not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                await self._send_json(send, 413, "Request body exceeds maximum size of 2 MB")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        sent = False

        async def replay_receive() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


async def _sandbox_context(
    session: AsyncSession,
    *,
    rpm_limit: int,
    default_budget_usd: float,
) -> AuthContext:
    tenant = await session.get(Tenant, SANDBOX_TENANT_ID)
    budget = tenant.daily_budget_usd if tenant is not None else default_budget_usd
    return AuthContext(
        tenant_id=SANDBOX_TENANT_ID,
        key_id=None,
        rpm_limit=rpm_limit,
        daily_budget_usd=budget,
        is_sandbox=True,
    )


async def authenticate_api_key(
    authorization: str | None,
    *,
    session: AsyncSession,
    sandbox_mode: bool,
    default_sandbox_rpm: int = DEFAULT_SANDBOX_RPM,
    default_sandbox_budget_usd: float = DEFAULT_DAILY_BUDGET_USD,
) -> AuthContext:
    """Validate Bearer virtual API key against SHA-256 key_hash in DB."""
    if not authorization or not authorization.strip():
        if sandbox_mode:
            return await _sandbox_context(
                session,
                rpm_limit=default_sandbox_rpm,
                default_budget_usd=default_sandbox_budget_usd,
            )
        raise HTTPException(status_code=401, detail="Missing API key")

    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Invalid authorization header")

    raw_token = parts[1].strip()
    if raw_token == SANDBOX_TOKEN:
        if sandbox_mode:
            return await _sandbox_context(
                session,
                rpm_limit=default_sandbox_rpm,
                default_budget_usd=default_sandbox_budget_usd,
            )
        raise HTTPException(status_code=401, detail="Invalid API key")

    if not raw_token.startswith("bf_live_"):
        raise HTTPException(status_code=401, detail="Invalid API key")

    key_hash = hash_api_key(raw_token)
    result = await session.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
    api_key = result.scalar_one_or_none()
    if api_key is None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    if api_key.revoked_at is not None:
        raise HTTPException(status_code=401, detail="API key has been revoked")

    return AuthContext(
        tenant_id=api_key.tenant_id,
        key_id=api_key.id,
        rpm_limit=api_key.rpm_limit,
        daily_budget_usd=api_key.daily_budget_usd,
        is_sandbox=False,
    )


async def check_rate_limit(
    redis_client: redis.Redis | None,
    auth: AuthContext,
    *,
    window_seconds: int = DEFAULT_RPM_WINDOW_SECONDS,
) -> None:
    """Enforce atomic Redis sliding-window RPM limit; fail open if Redis is unavailable."""
    scope = f"key:{auth.key_id}" if auth.key_id else f"tenant:{auth.tenant_id}"
    if redis_client is None:
        logger.warning("rate_limit_fail_open", scope=scope, reason="redis_unconfigured")
        return

    now_ms = int(time.time() * 1000)
    window_ms = window_seconds * 1000
    member = f"{now_ms}:{secrets.token_hex(4)}"
    rate_key = f"bf:rl:{scope}"

    try:
        res = await redis_client.eval(
            _SLIDING_WINDOW_LUA,
            1,
            rate_key,
            now_ms,
            window_ms,
            auth.rpm_limit,
            member,
        )
        allowed = int(res[0])
        retry_after = int(res[2]) if len(res) >= 3 else window_seconds
    except Exception as exc:
        logger.warning("rate_limit_fail_open", scope=scope, error=str(exc))
        return

    if allowed == 0:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(max(1, retry_after))},
        )


async def check_daily_budget(
    session: AsyncSession,
    auth: AuthContext,
    *,
    now: datetime | None = None,
) -> None:
    """Reject requests with 429 when tenant daily spend has reached the budget cap."""
    current = now or datetime.now(UTC)
    today = current.date().isoformat()
    usage = await session.get(DailyUsage, (auth.tenant_id, today))
    if usage is not None and usage.cost_spent_usd >= auth.daily_budget_usd:
        next_midnight = datetime(
            current.year, current.month, current.day, tzinfo=UTC
        ) + timedelta(days=1)
        retry_after = max(1, math.ceil((next_midnight - current).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail=f"Daily budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
            headers={"Retry-After": str(retry_after)},
        )


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_unspecified:
        return True
    if ip.is_multicast or ip.is_reserved:
        return True
    return any(ip in network for network in _BLOCKED_NETWORKS)


async def resolve_and_validate_upstream_url(url: str) -> tuple[str, str]:
    """Validate custom upstream URL and return (url, pinned_ip) to avoid DNS TOCTOU."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported upstream URL scheme: {parsed.scheme or '<empty>'}")

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Upstream URL must include a valid hostname")

    normalized = hostname.lower().rstrip(".")
    if normalized == "localhost" or normalized.endswith(".localhost"):
        raise ValueError("Upstream host localhost is blocked")

    try:
        literal_ip = ipaddress.ip_address(normalized)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_blocked_ip(literal_ip):
            raise ValueError(f"Upstream IP {literal_ip} is blocked")
        return url, str(literal_ip)

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    loop = asyncio.get_running_loop()
    try:
        addr_info = await loop.getaddrinfo(normalized, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Unable to resolve upstream host: {hostname}") from exc

    if not addr_info:
        raise ValueError(f"No DNS records found for upstream host: {hostname}")

    pinned_ip: str | None = None
    for info in addr_info:
        raw_ip = info[4][0]
        ip_addr = ipaddress.ip_address(raw_ip)
        if _is_blocked_ip(ip_addr):
            raise ValueError(f"Upstream host {hostname} resolves to blocked IP {ip_addr}")
        if pinned_ip is None:
            pinned_ip = str(ip_addr)

    assert pinned_ip is not None
    return url, pinned_ip


async def validate_upstream_url(url: str) -> str:
    """Validate custom upstream URL against SSRF rules. Raises ValueError if blocked."""
    validated_url, _ = await resolve_and_validate_upstream_url(url)
    return validated_url

```

## `backend\app\pipeline\pricing.py`
```python
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import tiktoken

MODELS_CREATED_TS = 1735689600


@dataclass(frozen=True)
class ModelPricing:
    model: str
    provider: str
    tier: str
    input_per_1m: float
    output_per_1m: float
    encoding: str


# USD per 1M input/output tokens.
PRICING_REGISTRY: dict[str, ModelPricing] = {
    "gpt-4o": ModelPricing("gpt-4o", "openai", "frontier", 2.50, 10.00, "o200k_base"),
    "gpt-4o-mini": ModelPricing("gpt-4o-mini", "openai", "fast", 0.15, 0.60, "o200k_base"),
    "claude-3-5-sonnet": ModelPricing(
        "claude-3-5-sonnet", "anthropic", "frontier", 3.00, 15.00, "cl100k_base"
    ),
    "claude-3-5-haiku": ModelPricing(
        "claude-3-5-haiku", "anthropic", "fast", 0.80, 4.00, "cl100k_base"
    ),
    "gemini-2.5-pro": ModelPricing(
        "gemini-2.5-pro", "google", "frontier", 1.25, 10.00, "cl100k_base"
    ),
    "gemini-2.5-flash": ModelPricing(
        "gemini-2.5-flash", "google", "fast", 0.30, 2.50, "cl100k_base"
    ),
    "sandbox-frontier": ModelPricing(
        "sandbox-frontier", "sandbox", "frontier", 2.50, 10.00, "o200k_base"
    ),
    "sandbox-fast": ModelPricing("sandbox-fast", "sandbox", "fast", 0.15, 0.60, "o200k_base"),
}

PROVIDER_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
}

DEFAULT_PRICING = PRICING_REGISTRY["gpt-4o"]


def infer_provider(model: str) -> str:
    pricing = PRICING_REGISTRY.get(model)
    if pricing is not None:
        return pricing.provider
    lower = model.lower()
    if lower.startswith("claude"):
        return "anthropic"
    if lower.startswith("gemini"):
        return "google"
    if lower.startswith("sandbox"):
        return "sandbox"
    return "openai"


def get_model_pricing(model: str) -> ModelPricing:
    if model in PRICING_REGISTRY:
        return PRICING_REGISTRY[model]
    provider = infer_provider(model)
    return ModelPricing(
        model=model,
        provider=provider,
        tier="frontier",
        input_per_1m=DEFAULT_PRICING.input_per_1m,
        output_per_1m=DEFAULT_PRICING.output_per_1m,
        encoding="cl100k_base",
    )


@lru_cache(maxsize=4)
def _load_encoding(name: str) -> tiktoken.Encoding | None:
    for candidate in (name, "o200k_base", "cl100k_base"):
        try:
            return tiktoken.get_encoding(candidate)
        except Exception:
            continue
    return None


def count_tokens(text: str, model: str | None = None) -> int:
    if not text:
        return 0
    enc_name = get_model_pricing(model).encoding if model else "o200k_base"
    encoder = _load_encoding(enc_name)
    if encoder is not None:
        return len(encoder.encode(text, disallowed_special=()))
    # Offline fallback when tiktoken BPE files cannot be downloaded.
    return max(1, len(text) // 4)


def count_messages_tokens(messages: Sequence[dict[str, Any]], model: str | None = None) -> int:
    total = 2
    for message in messages:
        total += 4
        role = message.get("role")
        if isinstance(role, str):
            total += count_tokens(role, model)
        content = message.get("content")
        if isinstance(content, str):
            total += count_tokens(content, model)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_val = part.get("text")
                    if isinstance(text_val, str):
                        total += count_tokens(text_val, model)
    return total


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = get_model_pricing(model)
    return (
        (max(0, input_tokens) / 1_000_000) * pricing.input_per_1m
        + (max(0, output_tokens) / 1_000_000) * pricing.output_per_1m
    )


def calculate_costs(
    baseline_model: str,
    served_model: str,
    tokens_in_orig: int,
    tokens_in_sent: int,
    tokens_out: int,
) -> tuple[float, float]:
    """Return (cost_baseline_usd, cost_actual_usd)."""
    baseline = calculate_cost(baseline_model, tokens_in_orig, tokens_out)
    actual = calculate_cost(served_model, tokens_in_sent, tokens_out)
    return round(baseline, 8), round(actual, 8)


def list_models() -> list[dict[str, Any]]:
    return [
        {
            "id": spec.model,
            "object": "model",
            "created": MODELS_CREATED_TS,
            "owned_by": spec.provider,
        }
        for spec in PRICING_REGISTRY.values()
    ]

```

## `backend\app\pipeline\redactor.py`
```python
import math
import re
from collections import Counter
from dataclasses import dataclass

REDACTED_API_KEY = "[REDACTED_API_KEY]"
REDACTED_JWT = "[REDACTED_JWT]"
REDACTED_EMAIL = "[REDACTED_EMAIL]"
REDACTED_PHONE = "[REDACTED_PHONE]"
REDACTED_CARD = "[REDACTED_CARD]"

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{10,}\b")
_API_KEY_RE = re.compile(
    r"\b(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|bf_live_[0-9a-fA-F]{8}_[0-9a-fA-F]{32}"
    r"|bf_live_[A-Za-z0-9_]{16,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r")\b"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"\+[1-9]\d{9,14}"
    r"|(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}[\s.-]?\d{5}[\s.-]\d{5}"
    r")(?!\w)"
)
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|secret[_-]?key|aws_secret_access_key|access[_-]?token|"
    r"auth[_-]?token|client[_-]?secret)"
    r"[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+=_-]{20,})[\"']?"
)
_HIGH_ENTROPY_RE = re.compile(
    r"\b(?=[A-Za-z0-9/+=_-]{32,}\b)"
    r"(?=[A-Za-z0-9/+=_-]*[a-z])"
    r"(?=[A-Za-z0-9/+=_-]*[A-Z])"
    r"(?=[A-Za-z0-9/+=_-]*\d)"
    r"[A-Za-z0-9/+=_-]{32,}\b"
)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


@dataclass(frozen=True)
class RedactionResult:
    redacted_text: str
    count: int
    tags: list[str]


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    length = len(value)
    counts = Counter(value)
    return -sum((freq / length) * math.log2(freq / length) for freq in counts.values())


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = ord(ch) - 48
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def redact_text(text: str) -> RedactionResult:
    """Scrub API keys, JWTs, emails, phone numbers, and Luhn-valid cards from text."""
    if not text:
        return RedactionResult(redacted_text=text, count=0, tags=[])

    count = 0
    tags: list[str] = []

    def _record(tag: str) -> None:
        nonlocal count
        count += 1
        if tag not in tags:
            tags.append(tag)

    def _sub_fixed(pattern: re.Pattern[str], placeholder: str, tag: str, value: str) -> str:
        def _repl(_match: re.Match[str]) -> str:
            _record(tag)
            return placeholder

        return pattern.sub(_repl, value)

    def _sub_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = raw.replace(" ", "").replace("-", "")
        if _luhn_valid(digits):
            _record("CARD")
            return REDACTED_CARD
        return raw

    def _sub_secret_assign(match: re.Match[str]) -> str:
        secret = match.group(1)
        if _shannon_entropy(secret) >= 3.5:
            _record("API_KEY")
            start, end = match.span(1)
            base = match.start(0)
            full = match.group(0)
            return f"{full[: start - base]}{REDACTED_API_KEY}{full[end - base :]}"
        return match.group(0)

    def _sub_high_entropy(match: re.Match[str]) -> str:
        token = match.group(0)
        if _UUID_RE.match(token) or "REDACTED_" in token:
            return token
        if _shannon_entropy(token) >= 4.2:
            _record("API_KEY")
            return REDACTED_API_KEY
        return token

    # Run higher-specificity patterns first so cards/phones never mangle JWTs or API keys.
    result = _sub_fixed(_JWT_RE, REDACTED_JWT, "JWT", text)
    result = _sub_fixed(_API_KEY_RE, REDACTED_API_KEY, "API_KEY", result)
    result = _sub_fixed(_EMAIL_RE, REDACTED_EMAIL, "EMAIL", result)
    result = _CARD_CANDIDATE_RE.sub(_sub_card, result)
    result = _sub_fixed(_PHONE_RE, REDACTED_PHONE, "PHONE", result)
    result = _SECRET_ASSIGN_RE.sub(_sub_secret_assign, result)
    result = _HIGH_ENTROPY_RE.sub(_sub_high_entropy, result)

    return RedactionResult(redacted_text=result, count=count, tags=tags)

```

## `backend\app\pipeline\telemetry.py`
```python
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import DailyUsage, RequestLog

try:
    from opentelemetry import trace as otel_trace
except ImportError:  # Optional dependency; no hard collector requirement.
    otel_trace = None

logger = structlog.get_logger("bifrost.telemetry")


@dataclass(frozen=True)
class TelemetryRecord:
    trace_id: str
    tenant_id: str
    provider: str
    model_requested: str
    model_served: str
    cache_status: str = "MISS"
    profile: str = "default"
    escalated: bool = False
    similarity_score: float | None = None
    tokens_in_orig: int = 0
    tokens_in_sent: int = 0
    tokens_out: int = 0
    cost_baseline_usd: float = 0.0
    cost_actual_usd: float = 0.0
    overhead_ms: float = 0.0
    ttft_ms: float = 0.0
    total_ms: float = 0.0
    redaction_count: int = 0
    finish_reasons: list[str] = field(default_factory=lambda: ["stop"])
    stage_timings: dict[str, float] = field(default_factory=dict)
    diff_payload: dict[str, Any] = field(default_factory=dict)


def build_genai_attributes(record: TelemetryRecord) -> dict[str, Any]:
    """Return OpenTelemetry GenAI semantic convention attributes."""
    return {
        "gen_ai.system": record.provider,
        "gen_ai.request.model": record.model_requested,
        "gen_ai.response.model": record.model_served,
        "gen_ai.usage.input_tokens": record.tokens_in_sent,
        "gen_ai.usage.output_tokens": record.tokens_out,
        "gen_ai.response.finish_reasons": record.finish_reasons,
    }


def emit_genai_telemetry(record: TelemetryRecord) -> dict[str, Any]:
    """Log GenAI attributes via structlog and emit an OTel span if configured."""
    attrs = build_genai_attributes(record)
    if otel_trace is not None:
        tracer = otel_trace.get_tracer("bifrost")
        with tracer.start_as_current_span("gen_ai.chat.completions") as span:
            for key, value in attrs.items():
                span.set_attribute(key, value)
            span.set_attribute("bifrost.trace_id", record.trace_id)
            span.set_attribute("bifrost.cache_status", record.cache_status)

    logger.info(
        "gen_ai.request.completed",
        trace_id=record.trace_id,
        tenant_id=record.tenant_id,
        cache_status=record.cache_status,
        similarity_score=record.similarity_score,
        overhead_ms=round(record.overhead_ms, 2),
        ttft_ms=round(record.ttft_ms, 2),
        total_ms=round(record.total_ms, 2),
        redaction_count=record.redaction_count,
        **attrs,
    )
    return attrs


async def persist_request_telemetry(
    session_factory: async_sessionmaker[AsyncSession] | None,
    record: TelemetryRecord,
) -> None:
    """Persist RequestLog and atomically upsert DailyUsage without blocking TTFT."""
    emit_genai_telemetry(record)
    if session_factory is None:
        return

    now = datetime.now(UTC)
    today = now.date().isoformat()
    tokens_saved = max(0, record.tokens_in_orig - record.tokens_in_sent)
    cost_saved = max(0.0, record.cost_baseline_usd - record.cost_actual_usd)
    cache_hit_inc = 1 if record.cache_status in {"L1_EXACT", "L2_SEMANTIC", "HIT"} else 0

    try:
        async with session_factory() as session:
            session.add(
                RequestLog(
                    trace_id=record.trace_id,
                    tenant_id=record.tenant_id,
                    created_at=now,
                    profile=record.profile,
                    cache_status=record.cache_status,
                    similarity_score=record.similarity_score,
                    model_requested=record.model_requested,
                    model_served=record.model_served,
                    escalated=record.escalated,
                    tokens_in_orig=record.tokens_in_orig,
                    tokens_in_sent=record.tokens_in_sent,
                    tokens_out=record.tokens_out,
                    cost_baseline_usd=record.cost_baseline_usd,
                    cost_actual_usd=record.cost_actual_usd,
                    overhead_ms=record.overhead_ms,
                    ttft_ms=record.ttft_ms,
                    total_ms=record.total_ms,
                    redaction_count=record.redaction_count,
                    stage_timings_json=json.dumps(record.stage_timings),
                    diff_payload_json=json.dumps(record.diff_payload),
                )
            )

            bind = session.get_bind()
            dialect = bind.dialect.name if bind is not None else "sqlite"
            insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
            stmt = insert_fn(DailyUsage).values(
                tenant_id=record.tenant_id,
                date=today,
                requests=1,
                cache_hits=cache_hit_inc,
                tokens_saved=tokens_saved,
                cost_saved_usd=cost_saved,
                cost_spent_usd=record.cost_actual_usd,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["tenant_id", "date"],
                set_={
                    "requests": DailyUsage.requests + 1,
                    "cache_hits": DailyUsage.cache_hits + cache_hit_inc,
                    "tokens_saved": DailyUsage.tokens_saved + tokens_saved,
                    "cost_saved_usd": DailyUsage.cost_saved_usd + cost_saved,
                    "cost_spent_usd": DailyUsage.cost_spent_usd + record.cost_actual_usd,
                },
            )
            await session.execute(stmt)
            await session.commit()
    except Exception as exc:
        logger.warning(
            "telemetry_persist_failed",
            trace_id=record.trace_id,
            error=str(exc),
        )

```

## `backend\app\pipeline\upstream.py`
```python
import asyncio
import hashlib
import json
import math
import time
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import structlog

from app.pipeline.guard import resolve_and_validate_upstream_url
from app.pipeline.pricing import PROVIDER_BASE_URLS, count_messages_tokens, count_tokens

DEFAULT_FAILURE_THRESHOLD = 5
DEFAULT_COOLDOWN_SECONDS = 30.0
SANDBOX_INTER_TOKEN_DELAY_S = 0.015

logger = structlog.get_logger("bifrost.upstream")


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    def __init__(self, provider: str, retry_after_s: int) -> None:
        super().__init__(f"Circuit breaker open for provider '{provider}'")
        self.provider = provider
        self.retry_after_s = max(1, retry_after_s)


class UpstreamError(RuntimeError):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class CircuitBreaker:
    """Async per-provider circuit breaker: CLOSED -> OPEN (5 failures) -> HALF_OPEN (30s)."""

    def __init__(
        self,
        provider: str,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider = provider
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self.state = CircuitState.CLOSED
        self.consecutive_failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    def seconds_until_retry(self) -> int:
        if self._opened_at is None:
            return max(1, math.ceil(self.cooldown_seconds))
        remaining = self.cooldown_seconds - (self._clock() - self._opened_at)
        return max(1, math.ceil(remaining))

    async def before_request(self) -> bool:
        async with self._lock:
            if self.state == CircuitState.CLOSED:
                return True
            if self.state == CircuitState.OPEN:
                if (
                    self._opened_at is not None
                    and self._clock() - self._opened_at >= self.cooldown_seconds
                ):
                    self.state = CircuitState.HALF_OPEN
                    self._probe_in_flight = True
                    logger.info("circuit_breaker_half_open", provider=self.provider)
                    return True
                return False
            # HALF_OPEN: permit a single probe request at a time.
            if self._probe_in_flight:
                return False
            self._probe_in_flight = True
            return True

    async def record_success(self) -> None:
        async with self._lock:
            if self.state != CircuitState.CLOSED:
                logger.info("circuit_breaker_closed", provider=self.provider)
            self.state = CircuitState.CLOSED
            self.consecutive_failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    async def record_failure(self) -> None:
        async with self._lock:
            self._probe_in_flight = False
            self.consecutive_failures += 1
            if (
                self.state == CircuitState.HALF_OPEN
                or self.consecutive_failures >= self.failure_threshold
            ):
                self.state = CircuitState.OPEN
                self._opened_at = self._clock()
                logger.warning(
                    "circuit_breaker_open",
                    provider=self.provider,
                    failures=self.consecutive_failures,
                    cooldown_seconds=self.cooldown_seconds,
                )


class CircuitBreakerRegistry:
    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        fallbacks: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._fallbacks = fallbacks or {}
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, provider: str) -> CircuitBreaker:
        breaker = self._breakers.get(provider)
        if breaker is None:
            breaker = CircuitBreaker(
                provider,
                failure_threshold=self.failure_threshold,
                cooldown_seconds=self.cooldown_seconds,
                clock=self._clock,
            )
            self._breakers[provider] = breaker
        return breaker

    async def acquire_target(
        self,
        provider: str,
        model: str,
        *,
        extra_fallbacks: Sequence[tuple[str, str]] = (),
    ) -> tuple[str, str, CircuitBreaker]:
        primary = self.get(provider)
        if await primary.before_request():
            return provider, model, primary

        candidates: list[tuple[str, str]] = list(extra_fallbacks)
        if provider in self._fallbacks:
            candidates.append(self._fallbacks[provider])

        for fb_provider, fb_model in candidates:
            fb_breaker = self.get(fb_provider)
            if await fb_breaker.before_request():
                logger.warning(
                    "circuit_breaker_fallback",
                    from_provider=provider,
                    to_provider=fb_provider,
                    to_model=fb_model,
                )
                return fb_provider, fb_model, fb_breaker

        raise CircuitOpenError(provider, primary.seconds_until_retry())


def create_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        http2=True,
        timeout=httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0),
        follow_redirects=False,
    )


def normalize_chat_completions_url(base_or_full_url: str) -> str:
    stripped = base_or_full_url.rstrip("/")
    if stripped.endswith("/chat/completions"):
        return stripped
    parsed = urlparse(stripped)
    path = parsed.path.rstrip("/")
    if path.endswith(("/v1", "/v1beta/openai", "/openai")):
        new_path = f"{path}/chat/completions"
    else:
        new_path = f"{path}/v1/chat/completions"
    return urlunparse(parsed._replace(path=new_path))


def _pin_url_to_ip(url: str, pinned_ip: str) -> tuple[str, str, str]:
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    port = parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    if port is not None and port != default_port:
        pinned_netloc = f"{ip_host}:{port}"
        host_header = f"{hostname}:{port}"
    else:
        pinned_netloc = ip_host
        host_header = hostname
    pinned_url = urlunparse(parsed._replace(netloc=pinned_netloc))
    return pinned_url, host_header, hostname


async def resolve_live_target(
    provider: str,
    custom_upstream_url: str | None,
) -> tuple[str, str | None]:
    """Return (chat_completions_url, pinned_ip). Custom URLs are SSRF-validated and IP-pinned."""
    if custom_upstream_url:
        normalized = normalize_chat_completions_url(custom_upstream_url.strip())
        validated_url, pinned_ip = await resolve_and_validate_upstream_url(normalized)
        return validated_url, pinned_ip

    base = PROVIDER_BASE_URLS.get(provider)
    if not base:
        raise ValueError(f"No default upstream URL configured for provider '{provider}'")
    return normalize_chat_completions_url(base), None


def _build_live_request(
    client: httpx.AsyncClient,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    stream: bool,
    pinned_ip: str | None,
) -> httpx.Request:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    extensions: dict[str, Any] = {}
    request_url = target_url
    if pinned_ip is not None:
        request_url, host_header, sni_hostname = _pin_url_to_ip(target_url, pinned_ip)
        headers["Host"] = host_header
        if urlparse(target_url).scheme == "https" and sni_hostname:
            # Preserve TLS SNI and cert hostname check against the pinned IP.
            extensions["sni_hostname"] = sni_hostname

    return client.build_request(
        "POST",
        request_url,
        json=payload,
        headers=headers,
        extensions=extensions,
    )


@dataclass
class StreamMetrics:
    model_served: str
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reasons: list[str] = field(default_factory=lambda: ["stop"])
    ttft_ms: float = 0.0
    _saw_token: bool = False
    _finish_set: set[str] = field(default_factory=set)
    _output_chunks: list[str] = field(default_factory=list)


def _extract_last_user_prompt(messages: Sequence[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            joined = " ".join(p for p in parts if isinstance(p, str)).strip()
            if joined:
                return joined
    return ""


def generate_sandbox_reply(messages: Sequence[dict[str, Any]], model: str) -> str:
    prompt = _extract_last_user_prompt(messages)
    digest = hashlib.sha256(f"{model}:{prompt}".encode()).hexdigest()[:8]
    snippet = prompt[:80] + ("..." if len(prompt) > 80 else "")
    if snippet:
        return (
            f"[Bifrost Sandbox {model} #{digest}] Processed your request: "
            f'"{snippet}". No external LLM API was called.'
        )
    return (
        f"[Bifrost Sandbox {model} #{digest}] Ready. "
        "Send a message to test routing, streaming, and telemetry at zero API spend."
    )


def build_sandbox_completion(
    messages: Sequence[dict[str, Any]],
    model: str,
    *,
    prompt_tokens: int | None = None,
) -> tuple[dict[str, Any], int, int]:
    reply = generate_sandbox_reply(messages, model)
    in_tokens = (
        prompt_tokens if prompt_tokens is not None else count_messages_tokens(messages, model)
    )
    out_tokens = count_tokens(reply, model)
    body = {
        "id": f"chatcmpl-sbx-{uuid.uuid4().hex[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": in_tokens,
            "completion_tokens": out_tokens,
            "total_tokens": in_tokens + out_tokens,
        },
    }
    return body, in_tokens, out_tokens


async def stream_sandbox_completion(
    messages: Sequence[dict[str, Any]],
    model: str,
    metrics: StreamMetrics,
    *,
    request_start: float,
    include_usage: bool = False,
    inter_token_delay_s: float = SANDBOX_INTER_TOKEN_DELAY_S,
) -> AsyncIterator[bytes]:
    reply = generate_sandbox_reply(messages, model)
    completion_id = f"chatcmpl-sbx-{uuid.uuid4().hex[:16]}"
    created = int(time.time())
    words = reply.split(" ")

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

    for idx, word in enumerate(words):
        if idx > 0 and inter_token_delay_s > 0:
            await asyncio.sleep(inter_token_delay_s)
        piece = word if idx == 0 else f" {word}"
        if not metrics._saw_token:
            metrics._saw_token = True
            metrics.ttft_ms = (time.perf_counter() - request_start) * 1000
        metrics._output_chunks.append(piece)
        chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n".encode()

    metrics.output_tokens = count_tokens("".join(metrics._output_chunks), model)
    metrics.finish_reasons = ["stop"]

    stop_chunk = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    yield f"data: {json.dumps(stop_chunk)}\n\n".encode()

    if include_usage:
        usage_chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [],
            "usage": {
                "prompt_tokens": metrics.input_tokens,
                "completion_tokens": metrics.output_tokens,
                "total_tokens": metrics.input_tokens + metrics.output_tokens,
            },
        }
        yield f"data: {json.dumps(usage_chunk)}\n\n".encode()

    yield b"data: [DONE]\n\n"


async def execute_live_json(
    client: httpx.AsyncClient,
    breaker: CircuitBreaker,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    pinned_ip: str | None,
) -> tuple[int, dict[str, Any]]:
    request = _build_live_request(
        client,
        payload=payload,
        api_key=api_key,
        target_url=target_url,
        stream=False,
        pinned_ip=pinned_ip,
    )
    try:
        response = await client.send(request)
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise UpstreamError(504, "Upstream provider timed out") from exc
    except httpx.TransportError as exc:
        await breaker.record_failure()
        raise UpstreamError(502, "Upstream provider connection error") from exc

    if response.status_code >= 500:
        await breaker.record_failure()
        raise UpstreamError(response.status_code, f"Upstream error ({response.status_code})")

    await breaker.record_success()
    try:
        data = response.json()
    except ValueError as exc:
        raise UpstreamError(502, "Upstream returned invalid JSON") from exc
    return response.status_code, data


def _update_metrics_from_sse_line(
    line: str,
    metrics: StreamMetrics,
    request_start: float,
) -> None:
    if not line.startswith("data:"):
        return
    raw = line[5:].strip()
    if not raw or raw == "[DONE]":
        return
    try:
        event = json.loads(raw)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    model = event.get("model")
    if isinstance(model, str) and model:
        metrics.model_served = model
    choices = event.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str) and content:
                    if not metrics._saw_token:
                        metrics._saw_token = True
                        metrics.ttft_ms = (time.perf_counter() - request_start) * 1000
                    metrics._output_chunks.append(content)
            reason = choice.get("finish_reason")
            if isinstance(reason, str) and reason:
                metrics._finish_set.add(reason)
    usage = event.get("usage")
    if isinstance(usage, dict):
        in_tok = usage.get("prompt_tokens")
        out_tok = usage.get("completion_tokens")
        if isinstance(in_tok, int):
            metrics.input_tokens = in_tok
        if isinstance(out_tok, int):
            metrics.output_tokens = out_tok


async def open_live_stream(
    client: httpx.AsyncClient,
    breaker: CircuitBreaker,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    pinned_ip: str | None,
    metrics: StreamMetrics,
    request_start: float,
) -> tuple[int, AsyncIterator[bytes] | dict[str, Any]]:
    """Open a streaming upstream request with zero-buffer SSE pass-through."""
    request = _build_live_request(
        client,
        payload=payload,
        api_key=api_key,
        target_url=target_url,
        stream=True,
        pinned_ip=pinned_ip,
    )
    try:
        response = await client.send(request, stream=True)
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise UpstreamError(504, "Upstream provider timed out") from exc
    except httpx.TransportError as exc:
        await breaker.record_failure()
        raise UpstreamError(502, "Upstream provider connection error") from exc

    if response.status_code >= 500:
        await response.aread()
        await response.aclose()
        await breaker.record_failure()
        raise UpstreamError(response.status_code, f"Upstream error ({response.status_code})")

    if response.status_code >= 400:
        raw_body = await response.aread()
        await response.aclose()
        await breaker.record_success()
        try:
            err_json = json.loads(raw_body)
        except ValueError:
            err_json = {"error": {"message": f"Upstream returned HTTP {response.status_code}"}}
        return response.status_code, err_json

    async def _iter_sse() -> AsyncIterator[bytes]:
        line_buffer = ""
        failed = False
        try:
            async for chunk in response.aiter_bytes():
                if not chunk:
                    continue
                # Yield raw bytes immediately before parsing telemetry metadata.
                yield chunk
                line_buffer += chunk.decode("utf-8", errors="ignore")
                while "\n" in line_buffer:
                    line, line_buffer = line_buffer.split("\n", 1)
                    _update_metrics_from_sse_line(line.strip(), metrics, request_start)
            if line_buffer.strip():
                _update_metrics_from_sse_line(line_buffer.strip(), metrics, request_start)
        except (httpx.TimeoutException, httpx.TransportError):
            failed = True
            await breaker.record_failure()
            raise
        finally:
            if not failed:
                await breaker.record_success()
            if metrics._finish_set:
                metrics.finish_reasons = sorted(metrics._finish_set)
            if metrics.output_tokens == 0 and metrics._output_chunks:
                metrics.output_tokens = count_tokens(
                    "".join(metrics._output_chunks), metrics.model_served
                )
            await response.aclose()

    return response.status_code, _iter_sse()

```

## `backend\app\routes\proxy.py`
```python
import time
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from app.pipeline.cache import (
    SemanticCache,
    should_bypass_cache,
    stream_cached_completion,
)
from app.pipeline.compressor import compress_messages
from app.pipeline.guard import authenticate_api_key, check_daily_budget, check_rate_limit
from app.pipeline.pricing import (
    calculate_costs,
    count_messages_tokens,
    infer_provider,
    list_models,
)
from app.pipeline.redactor import redact_text
from app.pipeline.telemetry import TelemetryRecord, persist_request_telemetry
from app.pipeline.upstream import (
    CircuitOpenError,
    StreamMetrics,
    UpstreamError,
    build_sandbox_completion,
    create_http_client,
    execute_live_json,
    open_live_stream,
    resolve_live_target,
    stream_sandbox_completion,
)

router = APIRouter(prefix="/v1", tags=["proxy"])

BIFROST_EXPOSED_HEADERS = [
    "X-Bifrost-Trace-Id",
    "X-Bifrost-Mode",
    "X-Bifrost-Cache",
    "X-Bifrost-Similarity",
    "X-Bifrost-Model-Served",
    "X-Bifrost-Tokens-Saved",
    "X-Bifrost-Cost-Saved-Usd",
    "X-Bifrost-Overhead-Ms",
    "X-Bifrost-Redactions",
]


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False


def _bifrost_headers(
    *,
    trace_id: str,
    mode: str,
    cache_status: str,
    model_served: str,
    tokens_saved: int,
    cost_saved_usd: float,
    overhead_ms: float,
    redaction_count: int,
    similarity_score: float | None = None,
) -> dict[str, str]:
    headers = {
        "X-Bifrost-Trace-Id": trace_id,
        "X-Bifrost-Mode": mode,
        "X-Bifrost-Cache": cache_status,
        "X-Bifrost-Model-Served": model_served,
        "X-Bifrost-Tokens-Saved": str(tokens_saved),
        "X-Bifrost-Cost-Saved-Usd": f"{cost_saved_usd:.6f}",
        "X-Bifrost-Overhead-Ms": f"{overhead_ms:.2f}",
        "X-Bifrost-Redactions": str(redaction_count),
    }
    if cache_status == "L2_SEMANTIC" and similarity_score is not None:
        headers["X-Bifrost-Similarity"] = f"{similarity_score:.4f}"
    return headers


def _redact_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, list[str]]:
    redacted: list[dict[str, Any]] = []
    total_count = 0
    tags: list[str] = []

    for message in messages:
        msg = dict(message)
        content = msg.get("content")
        if isinstance(content, str):
            res = redact_text(content)
            msg["content"] = res.redacted_text
            total_count += res.count
            for tag in res.tags:
                if tag not in tags:
                    tags.append(tag)
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_val = part.get("text")
                    if isinstance(text_val, str):
                        res = redact_text(text_val)
                        new_part = dict(part)
                        new_part["text"] = res.redacted_text
                        new_parts.append(new_part)
                        total_count += res.count
                        for tag in res.tags:
                            if tag not in tags:
                                tags.append(tag)
                        continue
                new_parts.append(part)
            msg["content"] = new_parts
        redacted.append(msg)

    return redacted, total_count, tags


def _completion_from_stream_metrics(trace_id: str, metrics: StreamMetrics) -> dict[str, Any]:
    text = "".join(metrics._output_chunks)
    finish_reason = metrics.finish_reasons[0] if metrics.finish_reasons else "stop"
    return {
        "id": f"chatcmpl-{trace_id[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": metrics.model_served,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": metrics.input_tokens,
            "completion_tokens": metrics.output_tokens,
            "total_tokens": metrics.input_tokens + metrics.output_tokens,
        },
    }


@router.get("/models")
async def get_models() -> dict[str, Any]:
    return {"object": "list", "data": list_models()}


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
    x_provider_key: str | None = Header(default=None, alias="X-Provider-Key"),
    x_upstream_url: str | None = Header(default=None, alias="X-Upstream-URL"),
    x_bifrost_profile: str | None = Header(default=None, alias="X-Bifrost-Profile"),
    x_bifrost_cache_bypass: str | None = Header(default=None, alias="X-Bifrost-Cache-Bypass"),
) -> JSONResponse | StreamingResponse:
    req_start = time.perf_counter()
    trace_id = uuid.uuid4().hex
    cfg = request.app.state.settings
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")

    profile = (x_bifrost_profile or "balanced").strip().lower() or "balanced"
    stage_timings: dict[str, float] = {}

    # 1-3. Auth -> Redis RPM rate limit -> daily budget cap.
    guard_start = time.perf_counter()
    async with session_factory() as session:
        auth = await authenticate_api_key(
            authorization,
            session=session,
            sandbox_mode=cfg.SANDBOX_MODE,
        )
        await check_rate_limit(getattr(request.app.state, "redis", None), auth)
        await check_daily_budget(session, auth)
    stage_timings["guard_ms"] = round((time.perf_counter() - guard_start) * 1000, 2)

    # 4. PII / secret redaction before cache lookup, compression, and upstream dispatch.
    redact_start = time.perf_counter()
    tokens_in_orig = count_messages_tokens(body.messages, body.model)
    redacted_messages, redaction_count, redaction_tags = _redact_messages(body.messages)
    stage_timings["redact_ms"] = round((time.perf_counter() - redact_start) * 1000, 2)

    provider_key = x_provider_key.strip() if x_provider_key and x_provider_key.strip() else None
    if provider_key is not None:
        mode = "live"
    elif cfg.SANDBOX_MODE:
        mode = "sandbox"
    else:
        raise HTTPException(
            status_code=400,
            detail="Missing X-Provider-Key header (sandbox mode is disabled)",
        )

    stream_opts = getattr(body, "stream_options", None)
    include_usage = isinstance(stream_opts, dict) and bool(stream_opts.get("include_usage"))
    cache: SemanticCache | None = getattr(request.app.state, "cache", None)
    bypass = should_bypass_cache(
        temperature=getattr(body, "temperature", None),
        n=getattr(body, "n", None),
        tools=getattr(body, "tools", None),
        tool_choice=getattr(body, "tool_choice", None),
        bypass_header=x_bifrost_cache_bypass,
    )

    # 5. L1/L2 Semantic Cache Lookup.
    cache_start = time.perf_counter()
    cache_status = "BYPASS" if bypass else "MISS"
    similarity_score: float | None = None
    hit = None
    if not bypass and cache is not None:
        hit = await cache.lookup(
            tenant_id=auth.tenant_id,
            model_requested=body.model,
            profile=profile,
            messages=redacted_messages,
        )
        if hit.status in {"L1_EXACT", "L2_SEMANTIC"} and hit.completion is not None:
            cache_status = hit.status
            similarity_score = hit.similarity_score
    stage_timings["cache_ms"] = round((time.perf_counter() - cache_start) * 1000, 2)

    if hit is not None and hit.completion is not None:
        stage_timings["compress_ms"] = 0.0
        stage_timings["upstream_ms"] = 0.0
        overhead_ms = (time.perf_counter() - req_start) * 1000
        model_served = hit.model_served or body.model
        provider = "sandbox" if mode == "sandbox" else infer_provider(model_served)
        tokens_saved = tokens_in_orig
        cost_base, cost_actual = calculate_costs(
            body.model, model_served, tokens_in_orig, 0, hit.tokens_out
        )
        cost_actual = 0.0
        cost_saved = cost_base
        diff_payload = {
            "redaction_tags": redaction_tags,
            "tokens_orig": tokens_in_orig,
            "tokens_sent": 0,
            "ratio": 0.0,
        }
        record = TelemetryRecord(
            trace_id=trace_id,
            tenant_id=auth.tenant_id,
            provider=provider,
            model_requested=body.model,
            model_served=model_served,
            cache_status=cache_status,
            profile=profile,
            escalated=False,
            similarity_score=similarity_score,
            tokens_in_orig=tokens_in_orig,
            tokens_in_sent=0,
            tokens_out=hit.tokens_out,
            cost_baseline_usd=cost_base,
            cost_actual_usd=cost_actual,
            overhead_ms=overhead_ms,
            ttft_ms=overhead_ms,
            total_ms=overhead_ms,
            redaction_count=redaction_count,
            finish_reasons=hit.finish_reasons or ["stop"],
            stage_timings=stage_timings,
            diff_payload=diff_payload,
        )
        headers = _bifrost_headers(
            trace_id=trace_id,
            mode=mode,
            cache_status=cache_status,
            model_served=model_served,
            tokens_saved=tokens_saved,
            cost_saved_usd=cost_saved,
            overhead_ms=overhead_ms,
            redaction_count=redaction_count,
            similarity_score=similarity_score,
        )
        if body.stream:
            headers["Cache-Control"] = "no-cache"
            headers["X-Accel-Buffering"] = "no"
            return StreamingResponse(
                stream_cached_completion(hit.completion, include_usage=include_usage),
                media_type="text/event-stream",
                headers=headers,
                background=BackgroundTask(persist_request_telemetry, session_factory, record),
            )
        background_tasks.add_task(persist_request_telemetry, session_factory, record)
        return JSONResponse(status_code=200, content=hit.completion, headers=headers)

    # 6. Safe Token Compression (on cache miss / bypass).
    compress_start = time.perf_counter()
    comp = compress_messages(redacted_messages, profile=profile, model=body.model)
    stage_timings["compress_ms"] = round((time.perf_counter() - compress_start) * 1000, 2)

    compressed_messages = comp.messages
    tokens_in_sent = comp.tokens_in_sent
    tokens_saved = comp.tokens_saved
    diff_payload = {**comp.diff_payload, "redaction_tags": redaction_tags}

    # Phase 2.2 hook: adaptive ONNX routing selects model_served and escalated flag.
    model_served = body.model
    provider = infer_provider(body.model)
    escalated = False

    overhead_ms = (time.perf_counter() - req_start) * 1000

    # --- Sandbox mode ($0 spend deterministic mock) ---
    if mode == "sandbox":
        provider = "sandbox"
        if body.stream:
            metrics = StreamMetrics(model_served=model_served, input_tokens=tokens_in_sent)
            delay_s = getattr(request.app.state, "sandbox_stream_delay_s", 0.015)
            upstream_start = time.perf_counter()

            async def _sandbox_bg() -> None:
                upstream_ms = (time.perf_counter() - upstream_start) * 1000
                total_ms = (time.perf_counter() - req_start) * 1000
                stage_timings["upstream_ms"] = round(upstream_ms, 2)
                cost_base, cost_actual = calculate_costs(
                    body.model,
                    metrics.model_served,
                    tokens_in_orig,
                    metrics.input_tokens,
                    metrics.output_tokens,
                )
                if not bypass and cache is not None:
                    completion = _completion_from_stream_metrics(trace_id, metrics)
                    await cache.store(
                        tenant_id=auth.tenant_id,
                        model_requested=body.model,
                        profile=profile,
                        messages=redacted_messages,
                        completion=completion,
                        model_served=metrics.model_served,
                        tokens_out=metrics.output_tokens,
                        finish_reasons=metrics.finish_reasons,
                    )
                await persist_request_telemetry(
                    session_factory,
                    TelemetryRecord(
                        trace_id=trace_id,
                        tenant_id=auth.tenant_id,
                        provider=provider,
                        model_requested=body.model,
                        model_served=metrics.model_served,
                        cache_status=cache_status,
                        profile=profile,
                        escalated=escalated,
                        similarity_score=similarity_score,
                        tokens_in_orig=tokens_in_orig,
                        tokens_in_sent=metrics.input_tokens,
                        tokens_out=metrics.output_tokens,
                        cost_baseline_usd=cost_base,
                        cost_actual_usd=cost_actual,
                        overhead_ms=overhead_ms,
                        ttft_ms=metrics.ttft_ms,
                        total_ms=total_ms,
                        redaction_count=redaction_count,
                        finish_reasons=metrics.finish_reasons,
                        stage_timings=stage_timings,
                        diff_payload=diff_payload,
                    ),
                )

            headers = _bifrost_headers(
                trace_id=trace_id,
                mode=mode,
                cache_status=cache_status,
                model_served=model_served,
                tokens_saved=tokens_saved,
                cost_saved_usd=0.0,
                overhead_ms=overhead_ms,
                redaction_count=redaction_count,
            )
            headers["Cache-Control"] = "no-cache"
            headers["X-Accel-Buffering"] = "no"
            return StreamingResponse(
                stream_sandbox_completion(
                    compressed_messages,
                    model_served,
                    metrics,
                    request_start=req_start,
                    include_usage=include_usage,
                    inter_token_delay_s=delay_s,
                ),
                media_type="text/event-stream",
                headers=headers,
                background=BackgroundTask(_sandbox_bg),
            )

        upstream_start = time.perf_counter()
        completion, in_tokens, out_tokens = build_sandbox_completion(
            compressed_messages,
            model_served,
            prompt_tokens=tokens_in_sent,
        )
        stage_timings["upstream_ms"] = round((time.perf_counter() - upstream_start) * 1000, 2)
        total_ms = (time.perf_counter() - req_start) * 1000
        cost_base, cost_actual = calculate_costs(
            body.model, model_served, tokens_in_orig, in_tokens, out_tokens
        )
        cost_saved = max(0.0, cost_base - cost_actual)
        if not bypass and cache is not None:
            background_tasks.add_task(
                cache.store,
                tenant_id=auth.tenant_id,
                model_requested=body.model,
                profile=profile,
                messages=redacted_messages,
                completion=completion,
                model_served=model_served,
                tokens_out=out_tokens,
                finish_reasons=["stop"],
            )
        background_tasks.add_task(
            persist_request_telemetry,
            session_factory,
            TelemetryRecord(
                trace_id=trace_id,
                tenant_id=auth.tenant_id,
                provider=provider,
                model_requested=body.model,
                model_served=model_served,
                cache_status=cache_status,
                profile=profile,
                escalated=escalated,
                similarity_score=similarity_score,
                tokens_in_orig=tokens_in_orig,
                tokens_in_sent=in_tokens,
                tokens_out=out_tokens,
                cost_baseline_usd=cost_base,
                cost_actual_usd=cost_actual,
                overhead_ms=overhead_ms,
                ttft_ms=total_ms,
                total_ms=total_ms,
                redaction_count=redaction_count,
                finish_reasons=["stop"],
                stage_timings=stage_timings,
                diff_payload=diff_payload,
            ),
        )
        return JSONResponse(
            status_code=200,
            content=completion,
            headers=_bifrost_headers(
                trace_id=trace_id,
                mode=mode,
                cache_status=cache_status,
                model_served=model_served,
                tokens_saved=tokens_saved,
                cost_saved_usd=cost_saved,
                overhead_ms=overhead_ms,
                redaction_count=redaction_count,
            ),
        )

    # --- Live BYOK mode ---
    assert provider_key is not None
    breakers = request.app.state.circuit_breakers
    http_client = getattr(request.app.state, "http_client", None)
    if http_client is None:
        http_client = create_http_client()
        request.app.state.http_client = http_client

    try:
        provider, model_served, breaker = await breakers.acquire_target(provider, body.model)
    except CircuitOpenError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_s)},
        ) from exc

    try:
        target_url, pinned_ip = await resolve_live_target(provider, x_upstream_url)
    except ValueError as exc:
        await breaker.record_success()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    upstream_payload = body.model_dump(exclude_none=True)
    upstream_payload["model"] = model_served
    upstream_payload["messages"] = compressed_messages

    if body.stream:
        metrics = StreamMetrics(model_served=model_served, input_tokens=tokens_in_sent)
        upstream_start = time.perf_counter()
        try:
            status_code, stream_or_err = await open_live_stream(
                http_client,
                breaker,
                payload=upstream_payload,
                api_key=provider_key,
                target_url=target_url,
                pinned_ip=pinned_ip,
                metrics=metrics,
                request_start=req_start,
            )
        except UpstreamError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        headers = _bifrost_headers(
            trace_id=trace_id,
            mode=mode,
            cache_status=cache_status,
            model_served=model_served,
            tokens_saved=tokens_saved,
            cost_saved_usd=0.0,
            overhead_ms=overhead_ms,
            redaction_count=redaction_count,
        )
        if isinstance(stream_or_err, dict):
            return JSONResponse(status_code=status_code, content=stream_or_err, headers=headers)

        async def _live_bg() -> None:
            upstream_ms = (time.perf_counter() - upstream_start) * 1000
            total_ms = (time.perf_counter() - req_start) * 1000
            stage_timings["upstream_ms"] = round(upstream_ms, 2)
            cost_base, cost_actual = calculate_costs(
                body.model,
                metrics.model_served,
                tokens_in_orig,
                metrics.input_tokens,
                metrics.output_tokens,
            )
            if not bypass and cache is not None and status_code == 200:
                completion = _completion_from_stream_metrics(trace_id, metrics)
                await cache.store(
                    tenant_id=auth.tenant_id,
                    model_requested=body.model,
                    profile=profile,
                    messages=redacted_messages,
                    completion=completion,
                    model_served=metrics.model_served,
                    tokens_out=metrics.output_tokens,
                    finish_reasons=metrics.finish_reasons,
                )
            await persist_request_telemetry(
                session_factory,
                TelemetryRecord(
                    trace_id=trace_id,
                    tenant_id=auth.tenant_id,
                    provider=provider,
                    model_requested=body.model,
                    model_served=metrics.model_served,
                    cache_status=cache_status,
                    profile=profile,
                    escalated=escalated,
                    similarity_score=similarity_score,
                    tokens_in_orig=tokens_in_orig,
                    tokens_in_sent=metrics.input_tokens,
                    tokens_out=metrics.output_tokens,
                    cost_baseline_usd=cost_base,
                    cost_actual_usd=cost_actual,
                    overhead_ms=overhead_ms,
                    ttft_ms=metrics.ttft_ms,
                    total_ms=total_ms,
                    redaction_count=redaction_count,
                    finish_reasons=metrics.finish_reasons,
                    stage_timings=stage_timings,
                    diff_payload=diff_payload,
                ),
            )

        headers["Cache-Control"] = "no-cache"
        headers["X-Accel-Buffering"] = "no"
        return StreamingResponse(
            stream_or_err,
            status_code=status_code,
            media_type="text/event-stream",
            headers=headers,
            background=BackgroundTask(_live_bg),
        )

    upstream_start = time.perf_counter()
    try:
        status_code, data = await execute_live_json(
            http_client,
            breaker,
            payload=upstream_payload,
            api_key=provider_key,
            target_url=target_url,
            pinned_ip=pinned_ip,
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    stage_timings["upstream_ms"] = round((time.perf_counter() - upstream_start) * 1000, 2)

    total_ms = (time.perf_counter() - req_start) * 1000
    resp_model = data.get("model") if isinstance(data.get("model"), str) else model_served
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tokens = usage.get("prompt_tokens")
    out_tokens = usage.get("completion_tokens")
    in_tok = int(in_tokens) if isinstance(in_tokens, int) else tokens_in_sent
    out_tok = int(out_tokens) if isinstance(out_tokens, int) else 0
    finish_reasons = [
        c["finish_reason"]
        for c in data.get("choices", [])
        if isinstance(c, dict) and isinstance(c.get("finish_reason"), str)
    ] or ["stop"]
    cost_base, cost_actual = calculate_costs(
        body.model, resp_model, tokens_in_orig, in_tok, out_tok
    )
    cost_saved = max(0.0, cost_base - cost_actual)

    if not bypass and cache is not None and status_code == 200:
        background_tasks.add_task(
            cache.store,
            tenant_id=auth.tenant_id,
            model_requested=body.model,
            profile=profile,
            messages=redacted_messages,
            completion=data,
            model_served=resp_model,
            tokens_out=out_tok,
            finish_reasons=finish_reasons,
        )

    background_tasks.add_task(
        persist_request_telemetry,
        session_factory,
        TelemetryRecord(
            trace_id=trace_id,
            tenant_id=auth.tenant_id,
            provider=provider,
            model_requested=body.model,
            model_served=resp_model,
            cache_status=cache_status,
            profile=profile,
            escalated=escalated,
            similarity_score=similarity_score,
            tokens_in_orig=tokens_in_orig,
            tokens_in_sent=in_tok,
            tokens_out=out_tok,
            cost_baseline_usd=cost_base,
            cost_actual_usd=cost_actual,
            overhead_ms=overhead_ms,
            ttft_ms=total_ms,
            total_ms=total_ms,
            redaction_count=redaction_count,
            finish_reasons=finish_reasons,
            stage_timings=stage_timings,
            diff_payload=diff_payload,
        ),
    )

    return JSONResponse(
        status_code=status_code,
        content=data,
        headers=_bifrost_headers(
            trace_id=trace_id,
            mode=mode,
            cache_status=cache_status,
            model_served=resp_model,
            tokens_saved=tokens_saved,
            cost_saved_usd=cost_saved,
            overhead_ms=overhead_ms,
            redaction_count=redaction_count,
        ),
    )

```

