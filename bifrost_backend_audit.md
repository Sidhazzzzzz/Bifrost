### backend/.env.example
```example
# Application environment (development | staging | production | test)
ENV=development

# Async SQLAlchemy database URL
# Local SQLite example: sqlite+aiosqlite:///./bifrost.db
# Docker Compose Postgres example:
DATABASE_URL=postgresql+asyncpg://bifrost:bifrost@postgres:5432/bifrost

# Redis connection URL
REDIS_URL=redis://redis:6379/0

# Sandbox mode (defaults to true)
SANDBOX_MODE=true

# Structlog / Python log level (DEBUG | INFO | WARNING | ERROR)
LOG_LEVEL=INFO

# Allowed CORS origins (JSON array or comma-separated list)
CORS_ORIGINS=["http://localhost:3000","http://localhost:5173"]

```

### backend/app/__init__.py
```py

```

### backend/app/config.py
```py
import json
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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
    TRUST_CF_HEADERS: bool = False
    ADMIN_API_KEY: str = ""
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        raw = value.strip()
        if not raw:
            return raw

        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
            return raw
        if scheme in {"postgres", "postgresql"}:
            scheme = "postgresql+asyncpg"

        if parts.query:
            params = parse_qsl(parts.query, keep_blank_values=True)
            has_ssl = any(k.lower() == "ssl" for k, _ in params)
            cleaned: list[tuple[str, str]] = []
            for key, val in params:
                low = key.lower()
                if low == "channel_binding":
                    continue
                if low == "sslmode" and val.lower() in {"require", "verify-full", "verify-ca"}:
                    if not has_ssl:
                        cleaned.append(("ssl", val.lower()))
                        has_ssl = True
                    continue
                cleaned.append((key, val))
            query = urlencode(cleaned)
        else:
            query = parts.query

        return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))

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

### backend/app/db/__init__.py
```py

```

### backend/app/db/models.py
```py
import hashlib
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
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
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RequestLog(Base):
    __tablename__ = "request_logs"
    __table_args__ = (
        Index("ix_request_logs_tenant_created", "tenant_id", "created_at"),
    )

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

### backend/app/db/session.py
```py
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

### backend/app/main.py
```py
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
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.db.session import create_engine, create_session_factory, init_db
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.guard import BodySizeLimitMiddleware
from app.pipeline.router import ComplexityRouter
from app.pipeline.upstream import CircuitBreakerRegistry, create_http_client
from app.routes.analytics import router as analytics_router
from app.routes.control import router as control_router
from app.routes.proxy import BIFROST_EXPOSED_HEADERS
from app.routes.proxy import router as proxy_router

HEALTH_CHECK_TIMEOUT_SECONDS = 2.0
_SENSITIVE_HEADER_KEYS = frozenset({"x-provider-key", "authorization"})
_CORS_ALLOW_METHODS = ["GET", "POST", "DELETE", "OPTIONS"]
_CORS_ALLOW_HEADERS = [
    "Authorization",
    "Content-Type",
    "X-Provider-Key",
    "X-Upstream-URL",
    "X-Bifrost-Profile",
    "X-Bifrost-Cache-Bypass",
    "X-Bifrost-Route",
    "X-Tenant-Id",
]
_CSP_SKIP_PATHS = frozenset({"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})
_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)
_STRICT_CSP = (
    b"content-security-policy",
    b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware applying OWASP security headers without buffering streams."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        skip_csp = path in _CSP_SKIP_PATHS

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers", []))
                existing = {name.lower() for name, _ in raw_headers}
                for name, value in _SECURITY_HEADERS:
                    if name not in existing:
                        raw_headers.append((name, value))
                if not skip_csp and _STRICT_CSP[0] not in existing:
                    raw_headers.append(_STRICT_CSP)
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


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
        app.state.http1_client = create_http_client(http2=False)
        app.state.circuit_breakers = CircuitBreakerRegistry()
        app.state.embedder = await EmbeddingEngine.create()
        app.state.router = await ComplexityRouter.create()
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
            await app.state.http1_client.aclose()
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
        allow_methods=_CORS_ALLOW_METHODS,
        allow_headers=_CORS_ALLOW_HEADERS,
        expose_headers=BIFROST_EXPOSED_HEADERS,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(proxy_router)
    app.include_router(analytics_router)
    app.include_router(control_router)

    @app.get("/health/live")
    @app.head("/health/live", include_in_schema=False)
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    @app.head("/health/ready", include_in_schema=False)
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

### backend/app/ml/router_meta.json
```json
{
  "feature_version": "v1",
  "embedding_model": "BAAI/bge-small-en-v1.5",
  "embedding_dim": 384,
  "structural_features": [
    "norm_token_count",
    "has_code_block",
    "norm_question_count",
    "norm_constraint_count",
    "reasoning_keyword_density",
    "norm_turn_depth"
  ],
  "total_feature_dim": 390,
  "class_labels": {
    "0": "fast",
    "1": "frontier"
  },
  "dataset": {
    "total": 624,
    "train": 493,
    "test": 131,
    "test_fast": 57,
    "test_frontier": 74,
    "fast": 312,
    "frontier": 312,
    "unique_groups": 304,
    "split_strategy": "GroupShuffleSplit(80/20) + StratifiedGroupKFold(5)",
    "categories": {
      "qa": 48,
      "summarization": 48,
      "translation": 48,
      "classification": 48,
      "formatting": 48,
      "math": 48,
      "system_design": 48,
      "debugging": 48,
      "algorithm_proof": 48,
      "security_audit": 48,
      "hard_fast": 72,
      "hard_frontier": 72
    }
  },
  "metrics": {
    "accuracy": 0.9313,
    "precision": 0.9577,
    "recall": 0.9189,
    "f1": 0.9379,
    "roc_auc": 0.9877,
    "brier_score": 0.0491,
    "cv_f1_mean": 0.9168,
    "cv_f1_std": 0.0266
  },
  "baseline_metrics": {
    "name": "rule_based_structural",
    "rule": "has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 or norm_token_count >= 0.06",
    "accuracy": 0.9084,
    "precision": 0.9697,
    "recall": 0.8649,
    "f1": 0.9143
  },
  "probability_quantiles": {
    "min": 0.037,
    "p25": 0.151,
    "p50": 0.716,
    "p75": 0.982,
    "max": 1.0
  },
  "profile_thresholds": {
    "eco": 0.72,
    "balanced": 0.5,
    "quality": 0.25,
    "aggressive": 0.8
  },
  "escalation_margin": 0.08,
  "onnx_size_bytes": 5466,
  "ort_max_abs_diff": 1.8e-07,
  "seed": 42
}

```

### backend/app/pipeline/__init__.py
```py

```

### backend/app/pipeline/cache.py
```py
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
MAX_L2_CONVERSATION_MESSAGES = 4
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
    return hashlib.sha256(_canonical_json(scope_tuple).encode("utf-8")).hexdigest()


def _non_system_query_length(messages: Sequence[dict[str, Any]]) -> int:
    parts = [
        f"{m.get('role', 'user')}: {_message_text(m)}"
        for m in messages
        if m.get("role") != "system"
    ]
    return len("\n".join(parts).strip())


def _l2_eligible(messages: Sequence[dict[str, Any]], query_text: str) -> bool:
    if not query_text:
        return False
    if _non_system_query_length(messages) > MAX_L2_QUERY_CHARS:
        return False
    if _has_non_text_content(messages):
        return False
    turn_count = sum(1 for m in messages if m.get("role") != "system")
    return turn_count <= MAX_L2_CONVERSATION_MESSAGES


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
                        entry = _VectorEntry(
                            entry_id=data["entry_id"],
                            scope_id=data["scope_id"],
                            vector=_decode_vector(data["vector"]),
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
        if self._embedder is None:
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

        query_vec = await self._embedder.embed(query_text)
        matrix = np.stack([item.vector for item in candidates], axis=0)
        sims = matrix @ query_vec
        best_idx = int(np.argmax(sims))
        best_sim = float(sims[best_idx])

        threshold = self._threshold_for(profile)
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
        if not _extract_completion_text(completion):
            return

        scope_id = _compute_scope_id(
            tenant_id,
            model_requested,
            profile,
            messages,
            mode=mode,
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
        if self._embedder is None:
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

```

### backend/app/pipeline/compressor.py
```py
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.pipeline.pricing import count_messages_tokens, count_tokens

ACTIVE_WINDOW_TURNS = 6
LONG_USER_TOKEN_THRESHOLD = 120
PREVIEW_CHARS = 240
MAX_JSON_BRACE_STARTS = 200
MAX_JSON_SCAN_BYTES = 32768

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_URL_RE = re.compile(r"https?://[^\s<>)\"']+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

# Deterministic boilerplate and verbose phrase rewrites that preserve meaning.
_PHRASE_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)^(?:hello|hi|hey)(?:\s+there(?:[,!.\s]+|$)|[,!]\s+)"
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
    brace_starts = 0
    scanned_bytes = 0
    while i < n and brace_starts < MAX_JSON_BRACE_STARTS and scanned_bytes < MAX_JSON_SCAN_BYTES:
        ch = text[i]
        if ch not in "{[":
            i += 1
            continue
        brace_starts += 1
        open_ch = ch
        close_ch = "}" if ch == "{" else "]"
        depth = 0
        in_str = False
        escape = False
        j = i
        matched_end: int | None = None
        while j < n and scanned_bytes < MAX_JSON_SCAN_BYTES:
            scanned_bytes += 1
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
                                    matched_end = j + 1
                            except ValueError:
                                pass
                        break
            j += 1
        if matched_end is not None:
            spans.append((i, matched_end))
            i = matched_end
        else:
            i += 1
    return spans


def _shield_segments(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Replace code blocks, inline code, URLs, and valid JSON with immutable tokens."""
    shields: list[tuple[str, str]] = []
    prefix = "__BFSHIELD_"
    while prefix in text:
        prefix += "X_"

    def _add(raw: str) -> str:
        token = f"{prefix}{len(shields)}__"
        shields.append((token, raw))
        return token

    # 1. Fenced code blocks first so internal code/URLs/JSON remain byte-identical.
    work = _FENCED_CODE_RE.sub(lambda m: _add(m.group(0)), text)

    # 2. Inline backtick code spans.
    work = _INLINE_CODE_RE.sub(lambda m: _add(m.group(0)), work)

    # 3. Valid JSON payloads.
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

    # 4. URLs.
    work = _URL_RE.sub(lambda m: _add(m.group(0)), work)
    return work, shields


def _restore_shields(text: str, shields: Sequence[tuple[str, str]]) -> str:
    result = text
    for token, raw in reversed(shields):
        result = result.replace(token, raw)
    return result


def _has_tool_activity(messages: Sequence[dict[str, Any]]) -> bool:
    return any(m.get("role") == "tool" or bool(m.get("tool_calls")) for m in messages)


def _collapse_whitespace(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in normalized.split("\n"):
        stripped_right = line.rstrip(" \t")
        leading_len = len(stripped_right) - len(stripped_right.lstrip(" \t"))
        leading = stripped_right[:leading_len]
        body = _MULTI_SPACE_RE.sub(" ", stripped_right[leading_len:])
        lines.append(leading + body)
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip("\n")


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
    if _has_tool_activity(messages):
        return messages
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
    changed = len(deduped) != len(orig_list)
    token_cache: dict[str, int] = {}

    def _cached_tokens(text: str) -> int:
        if text not in token_cache:
            token_cache[text] = count_tokens(text, model)
        return token_cache[text]

    for msg in deduped:
        role = str(msg.get("role", ""))
        new_msg = dict(msg)
        if role == "tool" or msg.get("tool_calls"):
            compressed_list.append(new_msg)
            continue
        content = msg.get("content")
        if isinstance(content, str):
            orig_msg_tokens = _cached_tokens(content)
            candidate = _compress_text(
                content, role=role, profile=norm_profile, orig_tokens=orig_msg_tokens
            )
            if candidate and candidate != content and _cached_tokens(candidate) < orig_msg_tokens:
                new_msg["content"] = candidate
                changed = True
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text")
                    if isinstance(txt, str):
                        orig_part_tokens = _cached_tokens(txt)
                        candidate = _compress_text(
                            txt, role=role, profile=norm_profile, orig_tokens=orig_part_tokens
                        )
                        if (
                            candidate
                            and candidate != txt
                            and _cached_tokens(candidate) < orig_part_tokens
                        ):
                            new_part = dict(part)
                            new_part["text"] = candidate
                            new_parts.append(new_part)
                            changed = True
                            continue
                new_parts.append(part)
            new_msg["content"] = new_parts
        compressed_list.append(new_msg)

    tokens_in_sent = count_messages_tokens(compressed_list, model) if changed else tokens_in_orig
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

### backend/app/pipeline/embedder.py
```py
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

```

### backend/app/pipeline/guard.py
```py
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
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.db.models import ApiKey, DailyUsage, Tenant, hash_api_key
from app.db.session import DEFAULT_DAILY_BUDGET_USD, SANDBOX_TENANT_ID

MAX_BODY_SIZE_BYTES = 2 * 1024 * 1024
DEFAULT_RPM_WINDOW_SECONDS = 60
BUDGET_TTL_SECONDS = 48 * 3600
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

# Atomic daily budget reservation: seed NX, check before incrementing, then INCRBYFLOAT + EXPIRE.
_RESERVE_BUDGET_LUA = """
local key = KEYS[1]
local db_spent = tonumber(ARGV[1])
local est = tonumber(ARGV[2])
local cap = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])

if db_spent > 0 then
    redis.call('SET', key, ARGV[1], 'EX', ttl, 'NX')
end
local current = tonumber(redis.call('GET', key) or '0')
if current + est > cap + 1e-9 then
    return {0, tostring(current)}
end
local updated = redis.call('INCRBYFLOAT', key, est)
redis.call('EXPIRE', key, ttl)
return {1, tostring(updated)}
"""

# Apply delta only when key exists; clamp at 0 so stale reservations never corrupt rebuilt state.
_RECONCILE_BUDGET_LUA = """
local key = KEYS[1]
local delta = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])

if redis.call('EXISTS', key) == 0 then
    return {0, '0'}
end
local updated = tonumber(redis.call('INCRBYFLOAT', key, delta))
if updated < 0 then
    redis.call('SET', key, '0', 'EX', ttl)
    return {1, '0'}
end
redis.call('EXPIRE', key, ttl)
return {1, tostring(updated)}
"""

logger = structlog.get_logger("bifrost.guard")


@dataclass(frozen=True)
class AuthContext:
    tenant_id: str
    key_id: str | None
    rpm_limit: int
    daily_budget_usd: float
    is_sandbox: bool = False
    role: str = "member"


@dataclass(frozen=True)
class ControlPlaneAuth:
    tenant_id: str
    is_admin: bool = False
    is_anonymous_sandbox: bool = False
    rpm_limit: int | None = None
    daily_budget_usd: float | None = None
    role: str = "member"


def extract_client_ip(request: Request) -> str:
    """Return client IP without trusting spoofable headers unless explicitly enabled."""
    settings = getattr(request.app.state, "settings", None)
    if getattr(settings, "TRUST_CF_HEADERS", False):
        cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            return cf_ip
        true_ip = (request.headers.get("true-client-ip") or "").strip()
        if true_ip:
            return true_ip
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        hops = [hop.strip() for hop in xff.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    return request.client.host if request.client else "unknown"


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

    tenant = await session.get(Tenant, api_key.tenant_id)
    effective_budget = (
        min(tenant.daily_budget_usd, api_key.daily_budget_usd)
        if tenant is not None
        else api_key.daily_budget_usd
    )

    return AuthContext(
        tenant_id=api_key.tenant_id,
        key_id=api_key.id,
        rpm_limit=api_key.rpm_limit,
        daily_budget_usd=effective_budget,
        is_sandbox=False,
        role=api_key.role,
    )


async def resolve_control_plane_auth(
    request: Request,
    authorization: str | None,
    session: AsyncSession,
) -> ControlPlaneAuth:
    """Resolve tenant and privilege context for /api/* control-plane and analytics endpoints."""
    cfg = request.app.state.settings
    admin_key = (getattr(cfg, "ADMIN_API_KEY", "") or "").strip()

    if admin_key and authorization and authorization.strip():
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
            if secrets.compare_digest(token.encode("utf-8"), admin_key.encode("utf-8")):
                requested_tenant = (request.headers.get("X-Tenant-Id") or "").strip()
                return ControlPlaneAuth(
                    tenant_id=requested_tenant or SANDBOX_TENANT_ID,
                    is_admin=True,
                    is_anonymous_sandbox=False,
                    role="owner",
                )

    if authorization and authorization.strip():
        auth = await authenticate_api_key(
            authorization,
            session=session,
            sandbox_mode=cfg.SANDBOX_MODE,
        )
        return ControlPlaneAuth(
            tenant_id=auth.tenant_id,
            is_admin=False,
            is_anonymous_sandbox=auth.is_sandbox,
            rpm_limit=auth.rpm_limit,
            daily_budget_usd=auth.daily_budget_usd,
            role=auth.role,
        )

    if cfg.SANDBOX_MODE:
        return ControlPlaneAuth(
            tenant_id=SANDBOX_TENANT_ID,
            is_admin=False,
            is_anonymous_sandbox=True,
            rpm_limit=DEFAULT_SANDBOX_RPM,
            daily_budget_usd=DEFAULT_DAILY_BUDGET_USD,
        )

    raise HTTPException(status_code=401, detail="Missing API key")


async def resolve_control_plane_tenant(
    request: Request,
    authorization: str | None,
    session: AsyncSession,
) -> str:
    """Resolve tenant scope for /api/* control-plane and analytics endpoints."""
    return (await resolve_control_plane_auth(request, authorization, session)).tenant_id


async def _enforce_sliding_window(
    redis_client: redis.Redis | None,
    *,
    scope: str,
    limit: int,
    window_seconds: int,
    detail: str,
) -> None:
    """Atomic Redis sliding-window limiter; fail open if Redis is unavailable."""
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
            limit,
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
            detail=detail,
            headers={"Retry-After": str(max(1, retry_after))},
        )


async def check_rate_limit(
    redis_client: redis.Redis | None,
    auth: AuthContext,
    *,
    client_ip: str | None = None,
    window_seconds: int = DEFAULT_RPM_WINDOW_SECONDS,
) -> None:
    """Enforce atomic Redis sliding-window RPM limit; fail open if Redis is unavailable."""
    if auth.key_id:
        scope = f"key:{auth.key_id}"
    elif auth.is_sandbox and client_ip:
        safe_ip = client_ip.strip() or "unknown"
        scope = f"ip:sandbox:{safe_ip}"
    else:
        scope = f"tenant:{auth.tenant_id}"
    await _enforce_sliding_window(
        redis_client,
        scope=scope,
        limit=auth.rpm_limit,
        window_seconds=window_seconds,
        detail="Rate limit exceeded",
    )


async def check_ip_rate_limit(
    redis_client: redis.Redis | None,
    client_ip: str,
    *,
    bucket: str,
    limit: int,
    window_seconds: int = DEFAULT_RPM_WINDOW_SECONDS,
) -> None:
    """Enforce atomic Redis sliding-window limit scoped to a client IP and route bucket."""
    safe_ip = (client_ip or "unknown").strip() or "unknown"
    await _enforce_sliding_window(
        redis_client,
        scope=f"ip:{bucket}:{safe_ip}",
        limit=limit,
        window_seconds=window_seconds,
        detail="Too many requests. Please wait before trying again.",
    )


def _seconds_until_next_utc_day(current: datetime) -> int:
    next_midnight = datetime(
        current.year, current.month, current.day, tzinfo=UTC
    ) + timedelta(days=1)
    return max(1, math.ceil((next_midnight - current).total_seconds()))


async def check_daily_budget(
    session: AsyncSession,
    auth: AuthContext,
    *,
    now: datetime | None = None,
) -> tuple[float, str]:
    """Reject requests with 429 when tenant daily spend has reached the budget cap.

    Returns (db_spent_usd, snapshot_date) so Redis reservations seed the matching UTC day.
    """
    current = now or datetime.now(UTC)
    today = current.date().isoformat()
    # Sandbox uses mock responses and stays RPM-limited so simulated spend never locks the demo.
    if auth.is_sandbox:
        return 0.0, today
    usage = await session.get(DailyUsage, (auth.tenant_id, today))
    spent = float(usage.cost_spent_usd) if usage is not None else 0.0
    if spent >= auth.daily_budget_usd:
        raise HTTPException(
            status_code=429,
            detail=f"Daily budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
            headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
        )
    return spent, today


async def reserve_daily_budget(
    redis_client: redis.Redis | None,
    auth: AuthContext,
    estimated_cost_usd: float,
    *,
    db_spent_usd: float = 0.0,
    snapshot_date: str | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    now: datetime | None = None,
) -> tuple[str, float] | None:
    """Atomically reserve estimated spend in Redis via Lua; fail open if Redis is unavailable."""
    if auth.is_sandbox or estimated_cost_usd <= 0.0:
        return None
    if redis_client is None:
        logger.warning("budget_reserve_fail_open", tenant_id=auth.tenant_id, reason="no_redis")
        return None

    current = now or datetime.now(UTC)
    today = current.date().isoformat()
    seed_spent = db_spent_usd
    if snapshot_date is not None and snapshot_date != today:
        if session_factory is not None:
            async with session_factory() as session:
                usage = await session.get(DailyUsage, (auth.tenant_id, today))
                seed_spent = float(usage.cost_spent_usd) if usage is not None else 0.0
        else:
            seed_spent = 0.0
        if seed_spent >= auth.daily_budget_usd:
            raise HTTPException(
                status_code=429,
                detail=f"Daily budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
                headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
            )

    key = f"bf:budget:{auth.tenant_id}:{today}"
    try:
        res = await redis_client.eval(
            _RESERVE_BUDGET_LUA,
            1,
            key,
            f"{seed_spent:.8f}",
            f"{estimated_cost_usd:.8f}",
            f"{auth.daily_budget_usd:.8f}",
            BUDGET_TTL_SECONDS,
        )
        allowed = int(res[0])
    except Exception as exc:
        logger.warning("budget_reserve_fail_open", tenant_id=auth.tenant_id, error=str(exc))
        return None

    if allowed == 0:
        raise HTTPException(
            status_code=429,
            detail=f"Daily budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
            headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
        )
    return today, estimated_cost_usd


async def reconcile_daily_budget(
    redis_client: redis.Redis | None,
    tenant_id: str,
    date_str: str,
    reserved_usd: float,
    actual_usd: float,
) -> None:
    """Reconcile Redis budget reservation with (actual - reserved); fail open on error."""
    if redis_client is None or not date_str:
        return
    delta = round(actual_usd - reserved_usd, 8)
    if delta == 0.0:
        return
    key = f"bf:budget:{tenant_id}:{date_str}"
    try:
        await redis_client.eval(
            _RECONCILE_BUDGET_LUA,
            1,
            key,
            f"{delta:.8f}",
            BUDGET_TTL_SECONDS,
        )
    except Exception as exc:
        logger.warning("budget_reconcile_failed", tenant_id=tenant_id, error=str(exc))


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global:
        return True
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

### backend/app/pipeline/pricing.py
```py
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
    "claude-sonnet-5-6": ModelPricing(
        "claude-sonnet-5-6", "anthropic", "frontier", 2.00, 10.00, "cl100k_base"
    ),
    "claude-haiku-5-5": ModelPricing(
        "claude-haiku-5-5", "anthropic", "fast", 0.10, 0.50, "cl100k_base"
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


# Sorted longest-first so dated/versioned IDs (e.g. gpt-4o-mini-2024-07-18) match gpt-4o-mini.
_SORTED_REGISTRY_KEYS: tuple[str, ...] = tuple(
    sorted(PRICING_REGISTRY.keys(), key=len, reverse=True)
)


def match_registered_model(model: str) -> ModelPricing | None:
    if model in PRICING_REGISTRY:
        return PRICING_REGISTRY[model]
    lower = model.lower()
    for key in _SORTED_REGISTRY_KEYS:
        if lower == key or lower.startswith(f"{key}-") or lower.startswith(f"{key}@"):
            return PRICING_REGISTRY[key]
    return None


def infer_provider(model: str) -> str:
    pricing = match_registered_model(model)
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


# Historical models retained strictly for classifying/pricing legacy RequestLog traces.
_LEGACY_PRICING: dict[str, ModelPricing] = {
    "claude-3-5-sonnet": ModelPricing(
        "claude-3-5-sonnet", "anthropic", "frontier", 3.00, 15.00, "cl100k_base"
    ),
    "claude-3-5-haiku": ModelPricing(
        "claude-3-5-haiku", "anthropic", "fast", 0.80, 4.00, "cl100k_base"
    ),
}
_SORTED_LEGACY_KEYS: tuple[str, ...] = tuple(
    sorted(_LEGACY_PRICING.keys(), key=len, reverse=True)
)


def get_model_pricing(model: str) -> ModelPricing:
    matched = match_registered_model(model)
    if matched is not None:
        return matched
    lower = model.lower()
    for key in _SORTED_LEGACY_KEYS:
        if lower == key or lower.startswith(f"{key}-") or lower.startswith(f"{key}@"):
            return _LEGACY_PRICING[key]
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

### backend/app/pipeline/redactor.py
```py
import math
import re
from collections import Counter
from dataclasses import dataclass

REDACTED_API_KEY = "[REDACTED_API_KEY]"
REDACTED_JWT = "[REDACTED_JWT]"
REDACTED_EMAIL = "[REDACTED_EMAIL]"
REDACTED_PHONE = "[REDACTED_PHONE]"
REDACTED_CARD = "[REDACTED_CARD]"
REDACTED_PASSWORD = "[REDACTED_PASSWORD]"
REDACTED_PRIVATE_KEY = "[REDACTED_PRIVATE_KEY]"

MAX_ENTROPY_TOKEN_LEN = 256

_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_PEM_END_RE = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
)
_API_KEY_RE = re.compile(
    r"\b(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,256}"
    r"|sk-or-v1-[0-9a-f]{64}"
    r"|sk-[A-Za-z0-9_-]{20,256}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|gsk_[A-Za-z0-9]{40,256}"
    r"|ghp_[A-Za-z0-9]{36}"
    r"|bf_live_[0-9a-fA-F]{8}_[0-9a-fA-F]{32}"
    r"|bf_live_[A-Za-z0-9_]{16,256}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r")\b"
)
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
    r"[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}(?![A-Za-z0-9-]|\.[A-Za-z0-9])"
)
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
    r"[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+=_-]{20,256})[\"']?"
)
_PASSWORD_ASSIGN_RE = re.compile(
    r"""(?i)\b(?:password|passwd)["']?\s*(?:=(?!=)|:)\s*(["'])([^"'\n]{1,256})\1"""
)
_ENV_PASSWORD_RE = re.compile(r"(?m)^[A-Z0-9_]*PASSWORD=([^\s#]{1,256})")
# Linear-time token scanner (excludes '/' so POSIX/URL paths are never matched or mangled).
_HIGH_ENTROPY_TOKEN_RE = re.compile(r"[A-Za-z0-9+=_-]+")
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
    """Scrub API keys, PEM keys, passwords, JWTs, emails, phones, and cards in linear time."""
    if not text:
        return RedactionResult(redacted_text=text, count=0, tags=[])

    count = 0
    tags: list[str] = []

    def _record(tag: str) -> None:
        nonlocal count
        count += 1
        if tag not in tags:
            tags.append(tag)

    def _sub_pem(source: str) -> str:
        if "-----BEGIN " not in source:
            return source
        parts: list[str] = []
        pos = 0
        for begin in _PEM_BEGIN_RE.finditer(source):
            start, begin_end = begin.span()
            if start < pos:
                continue
            parts.append(source[pos:start])
            window_end = min(len(source), begin_end + 8192)
            next_begin = _PEM_BEGIN_RE.search(source, begin_end, window_end)
            search_end = next_begin.start() if next_begin is not None else window_end
            end_match = _PEM_END_RE.search(source, begin_end, search_end)
            pos = end_match.end() if end_match is not None else begin_end
            _record("PRIVATE_KEY")
            parts.append(REDACTED_PRIVATE_KEY)
        if pos == 0:
            return source
        parts.append(source[pos:])
        return "".join(parts)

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

    def _sub_password_assign(match: re.Match[str]) -> str:
        secret = match.group(2)
        if "REDACTED_" in secret:
            return match.group(0)
        _record("PASSWORD")
        start, end = match.span(2)
        base = match.start(0)
        full = match.group(0)
        return f"{full[: start - base]}{REDACTED_PASSWORD}{full[end - base :]}"

    def _sub_env_password(match: re.Match[str]) -> str:
        secret = match.group(1)
        if "REDACTED_" in secret:
            return match.group(0)
        _record("PASSWORD")
        start, end = match.span(1)
        base = match.start(0)
        full = match.group(0)
        return f"{full[: start - base]}{REDACTED_PASSWORD}{full[end - base :]}"

    def _sub_high_entropy(source: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            token = match.group(0)
            tok_len = len(token)
            if tok_len < 32 or tok_len > MAX_ENTROPY_TOKEN_LEN:
                return token
            start, end = match.span(0)
            # Never redact segments sitting directly inside a POSIX or URL path.
            if (start > 0 and source[start - 1] == "/") or (
                end < len(source) and source[end] == "/"
            ):
                return token
            if _UUID_RE.match(token) or "REDACTED_" in token:
                return token
            has_lower = any("a" <= ch <= "z" for ch in token)
            has_upper = any("A" <= ch <= "Z" for ch in token)
            has_digit = any("0" <= ch <= "9" for ch in token)
            if not (has_lower and has_upper and has_digit):
                return token
            if _shannon_entropy(token) >= 4.2:
                _record("API_KEY")
                return REDACTED_API_KEY
            return token

        return _HIGH_ENTROPY_TOKEN_RE.sub(_repl, source)

    # Run higher-specificity patterns first so cards/phones never mangle keys or JWTs.
    result = _sub_pem(text)
    result = _sub_fixed(_JWT_RE, REDACTED_JWT, "JWT", result)
    result = _sub_fixed(_API_KEY_RE, REDACTED_API_KEY, "API_KEY", result)
    if "@" in result:
        result = _sub_fixed(_EMAIL_RE, REDACTED_EMAIL, "EMAIL", result)
    result = _CARD_CANDIDATE_RE.sub(_sub_card, result)
    result = _sub_fixed(_PHONE_RE, REDACTED_PHONE, "PHONE", result)
    result = _SECRET_ASSIGN_RE.sub(_sub_secret_assign, result)
    result = _PASSWORD_ASSIGN_RE.sub(_sub_password_assign, result)
    result = _ENV_PASSWORD_RE.sub(_sub_env_password, result)
    result = _sub_high_entropy(result)

    return RedactionResult(redacted_text=result, count=count, tags=tags)

```

### backend/app/pipeline/router.py
```py
import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from app.pipeline.embedder import EMBEDDING_DIM
from app.pipeline.pricing import (
    PRICING_REGISTRY,
    get_model_pricing,
    infer_provider,
    match_registered_model,
)

FEATURE_VERSION = "v1"
STRUCTURAL_FEATURE_NAMES: tuple[str, ...] = (
    "norm_token_count",
    "has_code_block",
    "norm_question_count",
    "norm_constraint_count",
    "reasoning_keyword_density",
    "norm_turn_depth",
)
TOTAL_FEATURE_DIM = EMBEDDING_DIM + len(STRUCTURAL_FEATURE_NAMES)

DEFAULT_ROUTER_MODEL_PATH = Path(__file__).resolve().parent.parent / "ml" / "router.onnx"
DEFAULT_THRESHOLD = 0.50
ESCALATION_MARGIN = 0.08
DEFAULT_INTRA_OP_THREADS = 2

PROFILE_THRESHOLDS: dict[str, float] = {
    "eco": 0.72,
    "balanced": 0.50,
    "quality": 0.25,
    "aggressive": 0.80,
}

# Build (provider, tier) -> model mapping directly from PRICING_REGISTRY.
_PROVIDER_TIER_MODELS: dict[tuple[str, str], str] = {}
for _spec in PRICING_REGISTRY.values():
    _PROVIDER_TIER_MODELS.setdefault((_spec.provider, _spec.tier), _spec.model)

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|```")
_CODE_HINT_RE = re.compile(
    r"\b(?:def\s+\w+\(|class\s+\w+[:(]|function\s+\w*\(|const\s+\w+\s*=|"
    r"SELECT\s+.+\s+FROM|Traceback\s+\(most recent call last\)|"
    r"import\s+[a-zA-Z_][\w.]*)\b"
)
_CONSTRAINT_RE = re.compile(
    r"\b(?:must|without|ensure|constraint|constraints|at least|at most|exactly|"
    r"strictly|edge case|edge cases|step[- ]by[- ]step|requirements?|invariants?|"
    r"trade[- ]?offs?|big[- ]?o|do not|cannot|never|only)\b",
    re.IGNORECASE,
)
_REASONING_KEYWORDS = frozenset(
    {
        "prove",
        "proof",
        "derive",
        "derivation",
        "theorem",
        "lemma",
        "induction",
        "complexity",
        "asymptotic",
        "amortized",
        "optimize",
        "optimization",
        "algorithm",
        "architecture",
        "distributed",
        "consensus",
        "sharding",
        "replication",
        "failover",
        "deadlock",
        "race",
        "concurrency",
        "memory",
        "leak",
        "vulnerability",
        "exploit",
        "threat",
        "audit",
        "security",
        "encryption",
        "cryptographic",
        "ssrf",
        "sqli",
        "xss",
        "debug",
        "diagnose",
        "regression",
        "compare",
        "evaluate",
        "analyze",
        "analyse",
        "design",
        "scalability",
        "latency",
        "throughput",
        "probability",
        "combinatorics",
        "integral",
        "derivative",
        "eigenvalue",
        "matrix",
        "differential",
        "recurrence",
        "dynamic",
        "graph",
        "shortest",
        "np",
        "reduction",
        "bottleneck",
        "idempotency",
        "consistency",
        "raft",
        "paxos",
        "quorum",
        "backpressure",
    }
)

logger = structlog.get_logger("bifrost.router")


@dataclass(frozen=True)
class RoutingDecision:
    tier: str  # "fast" | "frontier"
    model_served: str
    complexity_score: float | None
    escalated: bool
    reason: str


def get_profile_threshold(profile: str | None) -> float:
    key = (profile or "balanced").strip().lower()
    return PROFILE_THRESHOLDS.get(key, DEFAULT_THRESHOLD)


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


def _approx_token_count(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def extract_structural_features(
    messages: Sequence[dict[str, Any]],
    *,
    token_count: int | None = None,
) -> tuple[float, float, float, float, float, float]:
    """Return 6 normalized structural features matching train_router.py exactly."""
    non_system = [m for m in messages if m.get("role") != "system"]
    joined = "\n".join(_message_text(m) for m in non_system)

    if token_count is None:
        from app.pipeline.pricing import count_messages_tokens

        try:
            total_tokens = count_messages_tokens(messages)
        except Exception:
            total_tokens = _approx_token_count(joined)
    else:
        total_tokens = max(0, token_count)

    norm_token_count = min(1.0, total_tokens / 1000.0)
    has_code_block = (
        1.0
        if (_FENCED_CODE_RE.search(joined) or len(_CODE_HINT_RE.findall(joined)) >= 2)
        else 0.0
    )
    norm_question_count = min(1.0, joined.count("?") / 5.0)
    norm_constraint_count = min(1.0, len(_CONSTRAINT_RE.findall(joined)) / 6.0)

    words = _WORD_RE.findall(joined.lower())
    reasoning_hits = sum(1 for w in words if w in _REASONING_KEYWORDS)
    reasoning_density = (
        min(1.0, (reasoning_hits / len(words)) * 10.0) if words else 0.0
    )
    norm_turn_depth = min(1.0, len(non_system) / 10.0)

    return (
        float(norm_token_count),
        float(has_code_block),
        float(norm_question_count),
        float(norm_constraint_count),
        float(reasoning_density),
        float(norm_turn_depth),
    )


def build_feature_vector(
    embedding_vec: Any,
    messages: Sequence[dict[str, Any]],
    *,
    token_count: int | None = None,
) -> Any:
    """Concatenate 384-d normalized embedding and 6 structural features into float32[390]."""
    import numpy as np

    emb = np.asarray(embedding_vec, dtype=np.float32).reshape(-1)
    if emb.shape[0] != EMBEDDING_DIM:
        raise ValueError(f"Expected embedding dim {EMBEDDING_DIM}, got {emb.shape[0]}")
    struct = np.asarray(
        extract_structural_features(messages, token_count=token_count),
        dtype=np.float32,
    )
    return np.concatenate([emb, struct], axis=0).astype(np.float32, copy=False)


def resolve_tier_model(model_requested: str, tier: str) -> str:
    """Map a registered model (including dated prefixes) to its provider tier counterpart."""
    matched = match_registered_model(model_requested)
    if matched is None:
        return model_requested
    provider = infer_provider(matched.model)
    return _PROVIDER_TIER_MODELS.get((provider, tier), model_requested)


def decide_route(
    *,
    model_requested: str,
    profile: str | None,
    complexity_score: float | None,
    tools: Any = None,
    route_mode: str | None = None,
) -> RoutingDecision:
    """Pure routing policy applying pinned override, tools guard, and confidence band."""
    pinned = (route_mode or "").strip().lower() == "pinned"
    matched = match_registered_model(model_requested)
    pricing = get_model_pricing(model_requested)
    is_registered_fast = matched is not None and matched.tier == "fast"

    if pinned:
        return RoutingDecision(
            tier=pricing.tier,
            model_served=model_requested,
            complexity_score=complexity_score,
            escalated=False,
            reason="route_pinned",
        )

    if tools:
        frontier_model = resolve_tier_model(model_requested, "frontier")
        return RoutingDecision(
            tier="frontier",
            model_served=frontier_model,
            complexity_score=complexity_score,
            escalated=True,
            reason="tools_present",
        )

    if is_registered_fast:
        return RoutingDecision(
            tier="fast",
            model_served=model_requested,
            complexity_score=complexity_score,
            escalated=False,
            reason="fast_model_requested",
        )

    if complexity_score is None:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=None,
            escalated=False,
            reason="router_unavailable",
        )

    score = max(0.0, min(1.0, float(complexity_score)))
    threshold = get_profile_threshold(profile)

    if score >= threshold:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=score,
            escalated=False,
            reason="above_threshold",
        )

    if (threshold - ESCALATION_MARGIN) <= score < threshold:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=score,
            escalated=True,
            reason="low_confidence_escalation",
        )

    return RoutingDecision(
        tier="fast",
        model_served=resolve_tier_model(model_requested, "fast"),
        complexity_score=score,
        escalated=False,
        reason="below_threshold",
    )


def _load_onnx_session(model_path: Path, threads: int) -> Any:
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, threads)
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(
        str(model_path),
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )


def _extract_positive_prob(outputs: Sequence[Any]) -> float:
    if len(outputs) >= 2:
        probs = outputs[1]
        if isinstance(probs, list) and probs and isinstance(probs[0], dict):
            val = probs[0].get(1, probs[0].get("1", 0.0))
            return max(0.0, min(1.0, float(val)))
        row = probs[0]
        if len(row) >= 2:
            return max(0.0, min(1.0, float(row[1])))
        return max(0.0, min(1.0, float(row[0])))
    raw = outputs[0][0]
    return max(0.0, min(1.0, float(raw)))


class ComplexityRouter:
    """Singleton ONNX complexity router running CPU inference via asyncio.to_thread."""

    def __init__(
        self,
        session: Any | None = None,
        *,
        model_path: Path = DEFAULT_ROUTER_MODEL_PATH,
    ) -> None:
        self._session = session
        self._model_path = Path(model_path)
        self._input_name = session.get_inputs()[0].name if session is not None else "features"

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    @classmethod
    async def create(
        cls,
        model_path: Path | str = DEFAULT_ROUTER_MODEL_PATH,
        *,
        threads: int = DEFAULT_INTRA_OP_THREADS,
    ) -> "ComplexityRouter":
        path = Path(model_path)
        if not path.is_file():
            logger.warning("router_model_missing", path=str(path))
            return cls(session=None, model_path=path)
        session = await asyncio.to_thread(_load_onnx_session, path, threads)
        logger.info("router_loaded", path=str(path), feature_version=FEATURE_VERSION)
        return cls(session=session, model_path=path)

    def needs_embedding(
        self,
        *,
        model_requested: str,
        tools: Any = None,
        route_mode: str | None = None,
    ) -> bool:
        if self._session is None:
            return False
        if (route_mode or "").strip().lower() == "pinned":
            return False
        if tools:
            return False
        matched = match_registered_model(model_requested)
        if matched is not None and matched.tier == "fast":
            return False
        return True

    def score_sync(
        self,
        embedding_vec: Any,
        messages: Sequence[dict[str, Any]],
        *,
        token_count: int | None = None,
    ) -> float | None:
        if self._session is None or embedding_vec is None:
            return None
        import numpy as np

        features = build_feature_vector(
            embedding_vec, messages, token_count=token_count
        ).reshape(1, TOTAL_FEATURE_DIM)
        features = np.ascontiguousarray(features, dtype=np.float32)
        outputs = self._session.run(None, {self._input_name: features})
        return _extract_positive_prob(outputs)

    async def route(
        self,
        embedding_vec: Any,
        messages: Sequence[dict[str, Any]],
        *,
        model_requested: str,
        profile: str | None = "balanced",
        tools: Any = None,
        route_mode: str | None = None,
        token_count: int | None = None,
    ) -> RoutingDecision:
        score: float | None = None
        if self.needs_embedding(
            model_requested=model_requested,
            tools=tools,
            route_mode=route_mode,
        ):
            score = await asyncio.to_thread(
                self.score_sync,
                embedding_vec,
                messages,
                token_count=token_count,
            )
        return decide_route(
            model_requested=model_requested,
            profile=profile,
            complexity_score=score,
            tools=tools,
            route_mode=route_mode,
        )

```

### backend/app/pipeline/telemetry.py
```py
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
    accounting_date: str | None = None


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
    today = record.accounting_date or now.date().isoformat()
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

### backend/app/pipeline/upstream.py
```py
import asyncio
import hashlib
import json
import math
import time
import uuid
from collections import OrderedDict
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
MAX_CUSTOM_BREAKERS = 256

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

    def release_probe_nowait(self) -> None:
        """Release an in-flight HALF_OPEN probe without closing or resetting failures."""
        self._probe_in_flight = False
        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN

    async def release_probe(self) -> None:
        async with self._lock:
            self.release_probe_nowait()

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
        # Cross-provider fallback is opt-in; never silently reroute single-key BYOK requests.
        self._fallbacks = fallbacks or {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._custom_breakers: OrderedDict[str, CircuitBreaker] = OrderedDict()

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

    def get_custom(self, provider: str, upstream_host: str) -> CircuitBreaker:
        key = f"{provider}:{upstream_host.lower()}"
        breaker = self._custom_breakers.get(key)
        if breaker is not None:
            self._custom_breakers.move_to_end(key)
            return breaker
        breaker = CircuitBreaker(
            key,
            failure_threshold=self.failure_threshold,
            cooldown_seconds=self.cooldown_seconds,
            clock=self._clock,
        )
        self._custom_breakers[key] = breaker
        while len(self._custom_breakers) > MAX_CUSTOM_BREAKERS:
            self._custom_breakers.popitem(last=False)
        return breaker

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            provider: {
                "state": breaker.state.value,
                "consecutive_failures": breaker.consecutive_failures,
                "seconds_until_retry": (
                    0 if breaker.state == CircuitState.CLOSED else breaker.seconds_until_retry()
                ),
            }
            for provider, breaker in self._breakers.items()
        }

    async def acquire_target(
        self,
        provider: str,
        model: str,
        *,
        upstream_host: str | None = None,
        extra_fallbacks: Sequence[tuple[str, str]] = (),
    ) -> tuple[str, str, CircuitBreaker]:
        if upstream_host:
            custom = self.get_custom(provider, upstream_host)
            if await custom.before_request():
                return provider, model, custom
            raise CircuitOpenError(custom.provider, custom.seconds_until_retry())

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


def create_http_client(*, http2: bool = True) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        http2=http2,
        timeout=httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0),
        follow_redirects=False,
    )


def normalize_chat_completions_url(base_or_full_url: str) -> str:
    parsed = urlparse(base_or_full_url.strip())
    path = parsed.path.rstrip("/")
    if path.endswith("/chat/completions"):
        return urlunparse(parsed._replace(path=path))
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
    completed: bool = False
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

    metrics.completed = True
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
    except asyncio.CancelledError:
        breaker.release_probe_nowait()
        raise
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
    if not raw:
        return
    if raw == "[DONE]":
        metrics.completed = True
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
                metrics.completed = True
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
    except asyncio.CancelledError:
        breaker.release_probe_nowait()
        raise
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
        cancelled = False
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
        except (asyncio.CancelledError, GeneratorExit):
            cancelled = True
            metrics.completed = False
            # Release synchronously so GeneratorExit never awaits inside cleanup.
            breaker.release_probe_nowait()
            raise
        except (httpx.TimeoutException, httpx.TransportError):
            failed = True
            metrics.completed = False
            await breaker.record_failure()
            raise
        finally:
            if not failed and not cancelled:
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

### backend/app/routes/__init__.py
```py

```

### backend/app/routes/analytics.py
```py
import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from sqlalchemy import and_, case, func, or_, select

from app.db.models import DailyUsage, RequestLog
from app.db.session import SANDBOX_TENANT_ID
from app.pipeline.guard import resolve_control_plane_auth, resolve_control_plane_tenant
from app.pipeline.pricing import get_model_pricing

router = APIRouter(prefix="/api", tags=["analytics"])


def _session_factory(request: Request) -> Any:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return factory


def _parse_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _serialize_trace(row: RequestLog, *, include_diff_payload: bool = True) -> dict[str, Any]:
    return {
        "trace_id": row.trace_id,
        "tenant_id": row.tenant_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "profile": row.profile,
        "cache_status": row.cache_status,
        "similarity_score": row.similarity_score,
        "model_requested": row.model_requested,
        "model_served": row.model_served,
        "escalated": row.escalated,
        "tokens_in_orig": row.tokens_in_orig,
        "tokens_in_sent": row.tokens_in_sent,
        "tokens_saved": max(0, row.tokens_in_orig - row.tokens_in_sent),
        "tokens_out": row.tokens_out,
        "cost_baseline_usd": row.cost_baseline_usd,
        "cost_actual_usd": row.cost_actual_usd,
        "cost_saved_usd": round(max(0.0, row.cost_baseline_usd - row.cost_actual_usd), 8),
        "overhead_ms": row.overhead_ms,
        "ttft_ms": row.ttft_ms,
        "total_ms": row.total_ms,
        "redaction_count": row.redaction_count,
        "stage_timings": _parse_json(row.stage_timings_json),
        "diff_payload": _parse_json(row.diff_payload_json) if include_diff_payload else {},
    }


@router.get("/metrics/overview")
async def metrics_overview(
    request: Request,
    days: int = Query(default=7, ge=1, le=90),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with _session_factory(request)() as session:
        tenant_id = await resolve_control_plane_tenant(request, authorization, session)
        base_cond = and_(
            RequestLog.tenant_id == tenant_id,
            RequestLog.created_at >= cutoff,
        )
        is_l1_expr = RequestLog.cache_status == "L1_EXACT"
        is_l2_expr = RequestLog.cache_status == "L2_SEMANTIC"
        is_cached_expr = RequestLog.cache_status.in_(("L1_EXACT", "L2_SEMANTIC"))

        agg_row = (
            await session.execute(
                select(
                    func.count().label("total"),
                    func.coalesce(func.sum(case((is_l1_expr, 1), else_=0)), 0).label("hits_l1"),
                    func.coalesce(func.sum(case((is_l2_expr, 1), else_=0)), 0).label("hits_l2"),
                    func.coalesce(func.sum(RequestLog.tokens_in_orig), 0).label("tokens_orig"),
                    func.coalesce(func.sum(RequestLog.tokens_in_sent), 0).label("tokens_sent"),
                    func.coalesce(func.sum(RequestLog.cost_baseline_usd), 0.0).label("cost_base"),
                    func.coalesce(func.sum(RequestLog.cost_actual_usd), 0.0).label("cost_actual"),
                    func.coalesce(func.sum(RequestLog.overhead_ms), 0.0).label("sum_overhead_ms"),
                    func.coalesce(func.sum(RequestLog.ttft_ms), 0.0).label("sum_ttft_ms"),
                    func.coalesce(func.sum(RequestLog.redaction_count), 0).label(
                        "total_redactions"
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (and_(~is_cached_expr, RequestLog.escalated.is_(True)), 1),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("escalated"),
                ).where(base_cond)
            )
        ).one()

        total = int(agg_row.total)
        hits_l1 = int(agg_row.hits_l1)
        hits_l2 = int(agg_row.hits_l2)
        tokens_orig = int(agg_row.tokens_orig)
        tokens_sent = int(agg_row.tokens_sent)
        cost_base = float(agg_row.cost_base)
        cost_actual = float(agg_row.cost_actual)
        sum_overhead_ms = float(agg_row.sum_overhead_ms)
        sum_ttft_ms = float(agg_row.sum_ttft_ms)
        total_redactions = int(agg_row.total_redactions)
        routing = {
            "fast": 0,
            "frontier": 0,
            "escalated": int(agg_row.escalated),
            "cached": hits_l1 + hits_l2,
        }
        p95_overhead_ms = 0.0

        if total > 0:
            model_counts = (
                await session.execute(
                    select(RequestLog.model_served, func.count())
                    .where(
                        base_cond,
                        ~is_cached_expr,
                        RequestLog.escalated.is_(False),
                    )
                    .group_by(RequestLog.model_served)
                )
            ).all()
            for model_served, cnt in model_counts:
                if get_model_pricing(model_served).tier == "fast":
                    routing["fast"] += int(cnt)
                else:
                    routing["frontier"] += int(cnt)

            p95_idx = min(total - 1, max(0, math.ceil(0.95 * total) - 1))
            p95_overhead_ms = float(
                (
                    await session.execute(
                        select(RequestLog.overhead_ms)
                        .where(base_cond)
                        .order_by(RequestLog.overhead_ms.asc())
                        .offset(p95_idx)
                        .limit(1)
                    )
                ).scalar_one_or_none()
                or 0.0
            )

    tokens_saved = max(0, tokens_orig - tokens_sent)
    cost_saved = max(0.0, cost_base - cost_actual)
    return {
        "tenant_id": tenant_id,
        "days": days,
        "total_requests": total,
        "cache_hits_l1": hits_l1,
        "cache_hits_l2": hits_l2,
        "cache_hit_rate": round((hits_l1 + hits_l2) / total, 4) if total else 0.0,
        "tokens_orig": tokens_orig,
        "tokens_sent": tokens_sent,
        "tokens_saved": tokens_saved,
        "token_reduction_pct": round((tokens_saved / tokens_orig) * 100, 2) if tokens_orig else 0.0,
        "cost_baseline_usd": round(cost_base, 8),
        "cost_actual_usd": round(cost_actual, 8),
        "cost_saved_usd": round(cost_saved, 8),
        "cost_reduction_pct": round((cost_saved / cost_base) * 100, 2) if cost_base else 0.0,
        "avg_overhead_ms": round(sum_overhead_ms / total, 2) if total else 0.0,
        "p95_overhead_ms": round(p95_overhead_ms, 2),
        "avg_ttft_ms": round(sum_ttft_ms / total, 2) if total else 0.0,
        "total_redactions": total_redactions,
        "routing_breakdown": routing,
    }


@router.get("/metrics/timeseries")
async def metrics_timeseries(
    request: Request,
    days: int = Query(default=14, ge=1, le=90),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    start_date = today - timedelta(days=days - 1)
    async with _session_factory(request)() as session:
        tenant_id = await resolve_control_plane_tenant(request, authorization, session)
        result = await session.execute(
            select(DailyUsage).where(
                DailyUsage.tenant_id == tenant_id,
                DailyUsage.date >= start_date.isoformat(),
                DailyUsage.date <= today.isoformat(),
            )
        )
        by_date = {row.date: row for row in result.scalars().all()}

    series: list[dict[str, Any]] = []
    for offset in range(days):
        day_str = (start_date + timedelta(days=offset)).isoformat()
        usage = by_date.get(day_str)
        series.append(
            {
                "date": day_str,
                "requests": usage.requests if usage else 0,
                "cache_hits": usage.cache_hits if usage else 0,
                "tokens_saved": usage.tokens_saved if usage else 0,
                "cost_saved_usd": round(usage.cost_saved_usd, 8) if usage else 0.0,
                "cost_spent_usd": round(usage.cost_spent_usd, 8) if usage else 0.0,
            }
        )
    return {"tenant_id": tenant_id, "days": days, "series": series}


@router.get("/requests")
async def list_requests(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    cache_status: str | None = Query(default=None),
    model_served: str | None = Query(default=None),
    profile: str | None = Query(default=None),
    escalated: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        cp_auth = await resolve_control_plane_auth(request, authorization, session)
        tenant_id = cp_auth.tenant_id
        hide_previews = tenant_id == SANDBOX_TENANT_ID and cp_auth.is_anonymous_sandbox
        conditions = [RequestLog.tenant_id == tenant_id]
        if cache_status is not None:
            conditions.append(RequestLog.cache_status == cache_status)
        if model_served is not None:
            conditions.append(RequestLog.model_served == model_served)
        if profile is not None:
            conditions.append(RequestLog.profile == profile)
        if escalated is not None:
            conditions.append(RequestLog.escalated == escalated)
        if q is not None and (term := q.strip()):
            pattern = f"%{_escape_like(term)}%"
            conditions.append(
                or_(
                    RequestLog.trace_id.ilike(pattern, escape="\\"),
                    RequestLog.model_requested.ilike(pattern, escape="\\"),
                    RequestLog.model_served.ilike(pattern, escape="\\"),
                    RequestLog.cache_status.ilike(pattern, escape="\\"),
                )
            )

        total = int(
            (await session.execute(select(func.count()).select_from(RequestLog).where(*conditions)))
            .scalar_one()
        )
        rows = (
            await session.execute(
                select(RequestLog)
                .where(*conditions)
                .order_by(RequestLog.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()

    return {
        "tenant_id": tenant_id,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize_trace(row, include_diff_payload=not hide_previews) for row in rows],
    }


@router.get("/requests/{trace_id}")
async def get_request_detail(
    trace_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        cp_auth = await resolve_control_plane_auth(request, authorization, session)
        tenant_id = cp_auth.tenant_id
        hide_previews = tenant_id == SANDBOX_TENANT_ID and cp_auth.is_anonymous_sandbox
        row = (
            await session.execute(
                select(RequestLog).where(
                    RequestLog.trace_id == trace_id,
                    RequestLog.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return _serialize_trace(row, include_diff_payload=not hide_previews)

```

### backend/app/routes/control.py
```py
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.db.models import ApiKey, Tenant, generate_virtual_key
from app.db.session import SANDBOX_TENANT_ID
from app.pipeline.guard import (
    check_ip_rate_limit,
    extract_client_ip,
    resolve_control_plane_auth,
    resolve_control_plane_tenant,
)
from app.pipeline.router import DEFAULT_ROUTER_MODEL_PATH

router = APIRouter(prefix="/api", tags=["control"])
ROUTER_META_PATH = DEFAULT_ROUTER_MODEL_PATH.parent / "router_meta.json"
WORKSPACE_CREATE_RPM_LIMIT = 5


class CreateKeyRequest(BaseModel):
    rpm_limit: int = Field(default=60, ge=1, le=1000)
    daily_budget_usd: float = Field(default=5.0, ge=0.1, le=1000.0)


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Workspace name cannot be empty")
        return cleaned


def _session_factory(request: Request) -> Any:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return factory


def _serialize_key(key: ApiKey) -> dict[str, Any]:
    return {
        "id": key.id,
        "key_prefix": key.key_prefix,
        "role": key.role,
        "rpm_limit": key.rpm_limit,
        "daily_budget_usd": key.daily_budget_usd,
        "revoked_at": key.revoked_at.isoformat() if key.revoked_at else None,
        "created_at": key.created_at.isoformat() if key.created_at else None,
    }


def _load_router_meta(meta_path: Path = ROUTER_META_PATH) -> dict[str, Any] | None:
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


@router.post("/workspaces", status_code=201)
async def create_workspace(
    body: CreateWorkspaceRequest,
    request: Request,
) -> dict[str, Any]:
    client_ip = extract_client_ip(request)
    await check_ip_rate_limit(
        getattr(request.app.state, "redis", None),
        client_ip,
        bucket="workspaces",
        limit=WORKSPACE_CREATE_RPM_LIMIT,
        window_seconds=60,
    )
    tenant_id = f"ws_{uuid.uuid4().hex[:16]}"
    raw_key, key_prefix, key_hash = generate_virtual_key()
    async with _session_factory(request)() as session:
        tenant = Tenant(id=tenant_id, name=body.name)
        session.add(tenant)
        await session.flush()
        api_key = ApiKey(
            tenant_id=tenant_id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            role="owner",
            rpm_limit=60,
            daily_budget_usd=tenant.daily_budget_usd,
        )
        session.add(api_key)
        await session.commit()
    return {
        "tenant_id": tenant_id,
        "name": body.name,
        "api_key": raw_key,
        "key_prefix": key_prefix,
    }


@router.get("/keys")
async def list_keys(
    request: Request,
    authorization: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    async with _session_factory(request)() as session:
        tenant_id = await resolve_control_plane_tenant(request, authorization, session)
        rows = (
            await session.execute(
                select(ApiKey)
                .where(ApiKey.tenant_id == tenant_id)
                .order_by(ApiKey.created_at.desc())
            )
        ).scalars().all()
    return [_serialize_key(row) for row in rows]


@router.post("/keys", status_code=201)
async def create_key(
    body: CreateKeyRequest,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        cp_auth = await resolve_control_plane_auth(request, authorization, session)
        tenant_id = cp_auth.tenant_id
        if tenant_id == SANDBOX_TENANT_ID and cp_auth.is_anonymous_sandbox:
            raise HTTPException(
                status_code=403,
                detail="Sandbox keys are read-only. Create a private workspace or use a key.",
            )
        if not (cp_auth.is_admin or cp_auth.role == "owner"):
            raise HTTPException(
                status_code=403,
                detail="Only owner or admin keys can create virtual keys.",
            )
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found")
        if not cp_auth.is_admin:
            max_rpm = cp_auth.rpm_limit if cp_auth.rpm_limit is not None else 60
            max_budget = (
                min(cp_auth.daily_budget_usd, tenant.daily_budget_usd)
                if cp_auth.daily_budget_usd is not None
                else tenant.daily_budget_usd
            )
            if body.rpm_limit > max_rpm or body.daily_budget_usd > max_budget:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"Requested key limits exceed caller limits "
                        f"(max {max_rpm} RPM, ${max_budget:.2f}/day)"
                    ),
                )
        raw_key, key_prefix, key_hash = generate_virtual_key()
        api_key = ApiKey(
            tenant_id=tenant_id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            role="member",
            rpm_limit=body.rpm_limit,
            daily_budget_usd=body.daily_budget_usd,
        )
        session.add(api_key)
        await session.commit()
        await session.refresh(api_key)
    return {**_serialize_key(api_key), "api_key": raw_key}


@router.delete("/keys/{key_id}")
async def revoke_key(
    key_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        cp_auth = await resolve_control_plane_auth(request, authorization, session)
        tenant_id = cp_auth.tenant_id
        if tenant_id == SANDBOX_TENANT_ID and cp_auth.is_anonymous_sandbox:
            raise HTTPException(
                status_code=403,
                detail="Sandbox keys are read-only. Create a private workspace or use a key.",
            )
        if not (cp_auth.is_admin or cp_auth.role == "owner"):
            raise HTTPException(
                status_code=403,
                detail="Only owner or admin keys can revoke virtual keys.",
            )
        api_key = (
            await session.execute(
                select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if api_key is None:
            raise HTTPException(status_code=404, detail="API key not found")
        if api_key.revoked_at is None:
            if api_key.role == "owner":
                active_owners = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(ApiKey)
                            .where(
                                ApiKey.tenant_id == tenant_id,
                                ApiKey.role == "owner",
                                ApiKey.revoked_at.is_(None),
                            )
                        )
                    ).scalar_one()
                )
                if active_owners <= 1:
                    raise HTTPException(
                        status_code=400,
                        detail="Cannot revoke the last active owner key.",
                    )
            api_key.revoked_at = datetime.now(UTC)
            await session.commit()
            await session.refresh(api_key)
    return _serialize_key(api_key)


@router.get("/system/status")
async def system_status(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        await resolve_control_plane_tenant(request, authorization, session)

    cfg = request.app.state.settings
    embedder = getattr(request.app.state, "embedder", None)
    router_engine = getattr(request.app.state, "router", None)
    cache = getattr(request.app.state, "cache", None)
    breakers = getattr(request.app.state, "circuit_breakers", None)
    cache_stats = cache.get_stats() if cache is not None else {"entries_in_memory": 0}

    return {
        "sandbox_mode": cfg.SANDBOX_MODE,
        "embedder_mode": embedder.mode if embedder is not None else "unavailable",
        "router_ready": bool(router_engine is not None and router_engine.is_loaded),
        "router_meta": _load_router_meta(),
        "cache_entries_in_memory": cache_stats["entries_in_memory"],
        "cache_stats": cache_stats,
        "circuit_breakers": breakers.snapshot() if breakers is not None else {},
    }

```

### backend/app/routes/proxy.py
```py
import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from app.pipeline.cache import (
    SemanticCache,
    _embedding_query_text,
    should_bypass_cache,
    stream_cached_completion,
)
from app.pipeline.compressor import compress_messages
from app.pipeline.guard import (
    authenticate_api_key,
    check_daily_budget,
    check_rate_limit,
    extract_client_ip,
    reconcile_daily_budget,
    reserve_daily_budget,
)
from app.pipeline.pricing import (
    calculate_cost,
    calculate_costs,
    count_messages_tokens,
    infer_provider,
    list_models,
)
from app.pipeline.redactor import redact_text
from app.pipeline.router import ComplexityRouter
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
DEFAULT_RESERVE_OUTPUT_TOKENS = 1024
_PENDING_SETTLE_TASKS: set[asyncio.Task[Any]] = set()
_CACHE_SCOPE_KEYS = (
    "temperature",
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    "max_tokens",
    "max_completion_tokens",
    "response_format",
    "stop",
    "seed",
)
BIFROST_EXPOSED_HEADERS = [
    "X-Bifrost-Trace-Id", "X-Bifrost-Mode", "X-Bifrost-Cache", "X-Bifrost-Similarity",
    "X-Bifrost-Model-Served", "X-Bifrost-Tokens-Saved", "X-Bifrost-Cost-Saved-Usd",
    "X-Bifrost-Overhead-Ms", "X-Bifrost-Redactions", "X-Bifrost-Complexity-Score",
    "X-Bifrost-Escalated",
]


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False


def _headers(
    ctx: dict[str, Any], *, model: str, saved_tok: int, saved_usd: float, stream: bool = False
) -> dict[str, str]:
    h = {
        "X-Bifrost-Trace-Id": ctx["trace_id"],
        "X-Bifrost-Mode": ctx["mode"],
        "X-Bifrost-Cache": ctx["cache_status"],
        "X-Bifrost-Model-Served": model,
        "X-Bifrost-Tokens-Saved": str(saved_tok),
        "X-Bifrost-Cost-Saved-Usd": f"{saved_usd:.6f}",
        "X-Bifrost-Overhead-Ms": f"{ctx['overhead_ms']:.2f}",
        "X-Bifrost-Redactions": str(ctx["redaction_count"]),
        "X-Bifrost-Escalated": "true" if ctx.get("escalated") else "false",
    }
    if ctx.get("complexity_score") is not None:
        h["X-Bifrost-Complexity-Score"] = f"{ctx['complexity_score']:.4f}"
    if ctx["cache_status"] == "L2_SEMANTIC" and ctx["similarity_score"] is not None:
        h["X-Bifrost-Similarity"] = f"{ctx['similarity_score']:.4f}"
    if stream:
        h.update({"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    return h


def _redact_json_strings(value: Any) -> tuple[Any, int, list[str]]:
    if isinstance(value, str):
        res = redact_text(value)
        return res.redacted_text, res.count, res.tags
    if isinstance(value, list):
        total, tags, out = 0, [], []
        for item in value:
            new_item, cnt, item_tags = _redact_json_strings(item)
            out.append(new_item)
            total += cnt
            tags.extend(t for t in item_tags if t not in tags)
        return out, total, tags
    if isinstance(value, dict):
        total, tags, out = 0, [], {}
        for k, v in value.items():
            new_v, cnt, v_tags = _redact_json_strings(v)
            out[k] = new_v
            total += cnt
            tags.extend(t for t in v_tags if t not in tags)
        return out, total, tags
    return value, 0, []


def _redact_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, list[str]]:
    out: list[dict[str, Any]] = []
    total, tags = 0, []
    for raw in messages:
        msg, content = dict(raw), raw.get("content")
        if isinstance(content, str):
            res = redact_text(content)
            msg["content"], total = res.redacted_text, total + res.count
            tags.extend(t for t in res.tags if t not in tags)
        elif isinstance(content, list):
            parts = []
            for p in content:
                if (
                    isinstance(p, dict)
                    and p.get("type") == "text"
                    and isinstance(p.get("text"), str)
                ):
                    res = redact_text(p["text"])
                    parts.append({**p, "text": res.redacted_text})
                    total += res.count
                    tags.extend(t for t in res.tags if t not in tags)
                else:
                    parts.append(p)
            msg["content"] = parts
        tool_calls = raw.get("tool_calls")
        if isinstance(tool_calls, list):
            new_tcs = []
            for tc in tool_calls:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    fn = tc["function"]
                    args = fn.get("arguments")
                    if isinstance(args, str):
                        try:
                            parsed_args = json.loads(args)
                        except (ValueError, TypeError):
                            parsed_args = None
                        if isinstance(parsed_args, (dict, list)):
                            clean_args, arg_cnt, arg_tags = _redact_json_strings(parsed_args)
                            total += arg_cnt
                            tags.extend(t for t in arg_tags if t not in tags)
                            new_tcs.append(
                                {**tc, "function": {**fn, "arguments": json.dumps(clean_args)}}
                            )
                        else:
                            res = redact_text(args)
                            total += res.count
                            tags.extend(t for t in res.tags if t not in tags)
                            new_tcs.append(
                                {**tc, "function": {**fn, "arguments": res.redacted_text}}
                            )
                        continue
                new_tcs.append(tc)
            msg["tool_calls"] = new_tcs
        out.append(msg)
    return out, total, tags


def _stream_completion(trace_id: str, m: StreamMetrics) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{trace_id[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": m.model_served,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": "".join(m._output_chunks)},
            "finish_reason": m.finish_reasons[0] if m.finish_reasons else "stop",
        }],
        "usage": {
            "prompt_tokens": m.input_tokens,
            "completion_tokens": m.output_tokens,
            "total_tokens": m.input_tokens + m.output_tokens,
        },
    }


def _http_client(request: Request, *, pinned_ip: str | None) -> Any:
    if pinned_ip is not None:
        # Use HTTP/1.1 for IP-pinned custom URLs so Host never conflicts with HTTP/2 :authority.
        client = getattr(request.app.state, "http1_client", None)
        if client is not None:
            return client
        existing = getattr(request.app.state, "http_client", None)
        if existing is not None and getattr(existing, "_transport", None) is not None:
            return existing
        client = create_http_client(http2=False)
        request.app.state.http1_client = client
        return client
    client = getattr(request.app.state, "http_client", None)
    if client is None:
        client = create_http_client()
        request.app.state.http_client = client
    return client


def _claim_budget_reservation(ctx: dict[str, Any]) -> tuple[str, float] | None:
    if ctx.get("budget_settled"):
        return None
    ctx["budget_settled"] = True
    reservation = ctx.get("budget_reservation")
    ctx["budget_reservation"] = None
    return reservation


async def _settle_budget(
    ctx: dict[str, Any],
    *,
    status_code: int,
    stream_completed: bool,
    cost_actual: float,
    input_tokens: int | None = None,
) -> None:
    reservation = _claim_budget_reservation(ctx)
    if reservation is None:
        return
    res_date, res_amount = reservation
    if status_code >= 400:
        settled = 0.0
    elif not stream_completed:
        settled = res_amount if input_tokens == 0 else cost_actual
    else:
        settled = cost_actual
    task = asyncio.create_task(
        reconcile_daily_budget(ctx.get("redis"), ctx["tenant_id"], res_date, res_amount, settled)
    )
    _PENDING_SETTLE_TASKS.add(task)
    task.add_done_callback(_PENDING_SETTLE_TASKS.discard)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        pass


def _wrap_live_stream(
    inner: AsyncIterator[bytes],
    ctx: dict[str, Any],
    *,
    status_code: int,
    metrics: StreamMetrics,
) -> AsyncIterator[bytes]:
    async def _gen() -> AsyncIterator[bytes]:
        try:
            async for chunk in inner:
                yield chunk
        finally:
            try:
                await inner.aclose()
            except Exception:
                pass
            if status_code >= 400:
                cost_actual = 0.0
            elif not metrics.completed:
                cost_actual = (
                    calculate_cost(
                        metrics.model_served, metrics.input_tokens, metrics.output_tokens
                    )
                    if metrics.input_tokens > 0
                    else 0.0
                )
            else:
                _, cost_actual = calculate_costs(
                    ctx["model_requested"],
                    metrics.model_served,
                    ctx["tokens_in_orig"],
                    metrics.input_tokens,
                    metrics.output_tokens,
                )
            await _settle_budget(
                ctx,
                status_code=status_code,
                stream_completed=metrics.completed,
                cost_actual=cost_actual,
                input_tokens=metrics.input_tokens,
            )

    return _gen()


async def _finalize_and_persist(
    ctx: dict[str, Any], *, provider: str, model_served: str, status_code: int,
    stream_completed: bool, tokens_in_sent: int, tokens_out: int, ttft_ms: float, total_ms: float,
    finish_reasons: list[str], completion: dict[str, Any] | None = None, is_cache_hit: bool = False,
) -> None:
    if status_code >= 400:
        cost_base, cost_actual = 0.0, 0.0
    else:
        cost_base, cost_actual = calculate_costs(
            ctx["model_requested"], model_served, ctx["tokens_in_orig"], tokens_in_sent, tokens_out
        )
        if is_cache_hit:
            cost_actual = 0.0
    await _settle_budget(
        ctx,
        status_code=status_code,
        stream_completed=stream_completed,
        cost_actual=cost_actual,
    )
    cache: SemanticCache | None = ctx["cache"]
    if (
        not is_cache_hit and not ctx["bypass"] and not ctx["is_anon_byok"]
        and not ctx["upstream_host"] and cache is not None
        and status_code == 200 and stream_completed and completion is not None
    ):
        await cache.store(
            tenant_id=ctx["tenant_id"], model_requested=ctx["model_requested"],
            profile=ctx["profile"], messages=ctx["redacted_messages"], completion=completion,
            model_served=model_served, tokens_out=tokens_out, finish_reasons=finish_reasons,
            mode=ctx["mode"], upstream_host=ctx["upstream_host"],
            vector=ctx["miss_vector"], **ctx["cache_params"],
        )
    await persist_request_telemetry(
        ctx["session_factory"],
        TelemetryRecord(
            trace_id=ctx["trace_id"], tenant_id=ctx["tenant_id"], provider=provider,
            model_requested=ctx["model_requested"], model_served=model_served,
            cache_status=ctx["cache_status"], profile=ctx["profile"],
            escalated=bool(ctx.get("escalated", False)),
            similarity_score=ctx["similarity_score"], tokens_in_orig=ctx["tokens_in_orig"],
            tokens_in_sent=tokens_in_sent, tokens_out=tokens_out, cost_baseline_usd=cost_base,
            cost_actual_usd=cost_actual, overhead_ms=ctx["overhead_ms"], ttft_ms=ttft_ms,
            total_ms=total_ms, redaction_count=ctx["redaction_count"],
            finish_reasons=finish_reasons, stage_timings=ctx["stage_timings"],
            diff_payload=ctx["diff_payload"],
            accounting_date=ctx.get("accounting_date"),
        ),
    )


def _stream_bg(
    ctx: dict[str, Any], *, req_start: float, upstream_start: float,
    provider: str, status_code: int, metrics: StreamMetrics,
) -> BackgroundTask:
    async def _run() -> None:
        elapsed_ms = (time.perf_counter() - upstream_start) * 1000
        ctx["stage_timings"]["upstream_ms"] = round(elapsed_ms, 2)
        await _finalize_and_persist(
            ctx, provider=provider, model_served=metrics.model_served, status_code=status_code,
            stream_completed=metrics.completed, tokens_in_sent=metrics.input_tokens,
            tokens_out=metrics.output_tokens, ttft_ms=metrics.ttft_ms,
            total_ms=(time.perf_counter() - req_start) * 1000,
            finish_reasons=metrics.finish_reasons,
            completion=_stream_completion(ctx["trace_id"], metrics),
        )
    return BackgroundTask(_run)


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
    x_bifrost_route: str | None = Header(default=None, alias="X-Bifrost-Route"),
) -> JSONResponse | StreamingResponse:
    req_start, trace_id = time.perf_counter(), uuid.uuid4().hex
    cfg = request.app.state.settings
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    profile = (x_bifrost_profile or "balanced").strip().lower() or "balanced"
    timings: dict[str, float] = {}

    redis_client = getattr(request.app.state, "redis", None)
    t0 = time.perf_counter()
    client_ip = extract_client_ip(request)
    async with session_factory() as session:
        auth = await authenticate_api_key(
            authorization, session=session, sandbox_mode=cfg.SANDBOX_MODE
        )
        await check_rate_limit(redis_client, auth, client_ip=client_ip)
        db_spent_usd, budget_snapshot_date = await check_daily_budget(session, auth)
    timings["guard_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    t0 = time.perf_counter()
    tokens_in_orig = count_messages_tokens(body.messages, body.model)
    redacted_messages, redaction_count, redaction_tags = await asyncio.to_thread(
        _redact_messages, body.messages
    )
    timings["redact_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    provider_key = x_provider_key.strip() if x_provider_key and x_provider_key.strip() else None
    custom_upstream = x_upstream_url.strip() if x_upstream_url and x_upstream_url.strip() else None
    upstream_host = urlparse(custom_upstream).netloc.lower() if custom_upstream else ""
    if provider_key is not None:
        mode = "live"
    elif cfg.SANDBOX_MODE:
        mode = "sandbox"
    else:
        raise HTTPException(
            status_code=400, detail="Missing X-Provider-Key header (sandbox mode is disabled)"
        )
    is_anon_byok = auth.is_sandbox and mode == "live"

    stream_opts = getattr(body, "stream_options", None)
    include_usage = isinstance(stream_opts, dict) and bool(stream_opts.get("include_usage"))
    cache: SemanticCache | None = getattr(request.app.state, "cache", None)
    cache_params = {k: getattr(body, k, None) for k in _CACHE_SCOPE_KEYS}
    tools_arg = getattr(body, "tools", None)
    tool_choice_arg = getattr(body, "tool_choice", None)
    functions_arg = getattr(body, "functions", None)
    function_call_arg = getattr(body, "function_call", None)
    bypass = (
        custom_upstream is not None
        or is_anon_byok
        or should_bypass_cache(
            temperature=getattr(body, "temperature", None), n=getattr(body, "n", None),
            tools=tools_arg, tool_choice=tool_choice_arg,
            functions=functions_arg, function_call=function_call_arg,
            bypass_header=x_bifrost_cache_bypass,
        )
    )

    t0 = time.perf_counter()
    cache_status, similarity, miss_vector, hit = "BYPASS" if bypass else "MISS", None, None, None
    if not bypass and cache is not None:
        hit = await cache.lookup(
            tenant_id=auth.tenant_id, model_requested=body.model,
            profile=profile, messages=redacted_messages,
            mode=mode, upstream_host=upstream_host, **cache_params,
        )
        miss_vector = hit.vector
        if hit.status in {"L1_EXACT", "L2_SEMANTIC"} and hit.completion is not None:
            cache_status, similarity = hit.status, hit.similarity_score
    timings["cache_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    ctx: dict[str, Any] = {
        "session_factory": session_factory, "cache": cache, "bypass": bypass, "mode": mode,
        "redis": redis_client, "budget_reservation": None, "budget_settled": False,
        "accounting_date": budget_snapshot_date,
        "upstream_host": upstream_host, "is_anon_byok": is_anon_byok,
        "trace_id": trace_id, "tenant_id": auth.tenant_id, "model_requested": body.model,
        "cache_status": cache_status, "profile": profile, "similarity_score": similarity,
        "tokens_in_orig": tokens_in_orig, "redaction_count": redaction_count,
        "stage_timings": timings, "redacted_messages": redacted_messages,
        "cache_params": cache_params, "miss_vector": miss_vector, "overhead_ms": 0.0,
        "escalated": False, "complexity_score": None,
        "diff_payload": {"redaction_tags": redaction_tags},
    }

    if hit is not None and hit.completion is not None:
        timings.update({"route_ms": 0.0, "compress_ms": 0.0, "upstream_ms": 0.0})
        ctx["overhead_ms"] = (time.perf_counter() - req_start) * 1000
        model_served = hit.model_served or body.model
        provider = "sandbox" if mode == "sandbox" else infer_provider(model_served)
        cost_base, _ = calculate_costs(body.model, model_served, tokens_in_orig, 0, hit.tokens_out)
        ctx["diff_payload"] = {
            "redaction_tags": redaction_tags, "tokens_orig": tokens_in_orig,
            "tokens_sent": 0, "ratio": 0.0,
        }
        persist_kw = dict(
            provider=provider, model_served=model_served, status_code=200, stream_completed=True,
            tokens_in_sent=0, tokens_out=hit.tokens_out, ttft_ms=ctx["overhead_ms"],
            total_ms=ctx["overhead_ms"], finish_reasons=hit.finish_reasons or ["stop"],
            is_cache_hit=True,
        )
        hdr = _headers(ctx, model=model_served, saved_tok=tokens_in_orig, saved_usd=cost_base,
                       stream=body.stream)
        if body.stream:
            return StreamingResponse(
                stream_cached_completion(hit.completion, include_usage=include_usage),
                media_type="text/event-stream", headers=hdr,
                background=BackgroundTask(_finalize_and_persist, ctx, **persist_kw),
            )
        background_tasks.add_task(_finalize_and_persist, ctx, **persist_kw)
        return JSONResponse(status_code=200, content=hit.completion, headers=hdr)

    model_served = body.model
    router_engine: ComplexityRouter | None = getattr(request.app.state, "router", None)
    router_tools = (
        tools_arg
        or functions_arg
        or (tool_choice_arg if tool_choice_arg is not None else None)
        or (function_call_arg if function_call_arg is not None else None)
    )
    t0 = time.perf_counter()
    if router_engine is not None:
        if miss_vector is None and router_engine.needs_embedding(
            model_requested=body.model, tools=router_tools, route_mode=x_bifrost_route
        ):
            embedder = getattr(request.app.state, "embedder", None)
            q_text = _embedding_query_text(redacted_messages)
            if embedder is not None and q_text:
                miss_vector = await embedder.embed(q_text)
                ctx["miss_vector"] = miss_vector
        decision = await router_engine.route(
            miss_vector, redacted_messages, model_requested=body.model,
            profile=profile, tools=router_tools, route_mode=x_bifrost_route,
            token_count=tokens_in_orig,
        )
        model_served = decision.model_served
        ctx["escalated"] = decision.escalated
        ctx["complexity_score"] = decision.complexity_score
    timings["route_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    t0 = time.perf_counter()
    comp = compress_messages(redacted_messages, profile=profile, model=body.model)
    timings["compress_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    if is_anon_byok:
        ctx["diff_payload"] = {
            "redaction_tags": redaction_tags,
            "tokens_orig": comp.tokens_in_orig,
            "tokens_sent": comp.tokens_in_sent,
            "ratio": comp.diff_payload["ratio"],
        }
    else:
        ctx["diff_payload"] = {**comp.diff_payload, "redaction_tags": redaction_tags}
    ctx["overhead_ms"] = (time.perf_counter() - req_start) * 1000
    provider = "sandbox" if mode == "sandbox" else infer_provider(model_served)
    max_out_raw = getattr(body, "max_completion_tokens", None)
    if not isinstance(max_out_raw, int) or max_out_raw <= 0:
        max_out_raw = getattr(body, "max_tokens", None)
    est_out = (
        max_out_raw
        if isinstance(max_out_raw, int) and max_out_raw > 0
        else DEFAULT_RESERVE_OUTPUT_TOKENS
    )
    est_cost_usd = calculate_cost(model_served, comp.tokens_in_sent, est_out)

    if mode == "sandbox":
        reservation = await reserve_daily_budget(
            redis_client,
            auth,
            est_cost_usd,
            db_spent_usd=db_spent_usd,
            snapshot_date=budget_snapshot_date,
            session_factory=session_factory,
        )
        ctx["budget_reservation"] = reservation
        if reservation is not None:
            ctx["accounting_date"] = reservation[0]
        t0 = time.perf_counter()
        if body.stream:
            m = StreamMetrics(model_served=model_served, input_tokens=comp.tokens_in_sent)
            delay_s = getattr(request.app.state, "sandbox_stream_delay_s", 0.015)
            cb, ca = calculate_costs(
                body.model, model_served, tokens_in_orig, comp.tokens_in_sent, 0
            )
            return StreamingResponse(
                _wrap_live_stream(
                    stream_sandbox_completion(
                        comp.messages, model_served, m, request_start=req_start,
                        include_usage=include_usage, inter_token_delay_s=delay_s,
                    ),
                    ctx, status_code=200, metrics=m,
                ),
                media_type="text/event-stream",
                headers=_headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                                 saved_usd=max(0.0, cb - ca), stream=True),
                background=_stream_bg(ctx, req_start=req_start, upstream_start=t0,
                                      provider=provider, status_code=200, metrics=m),
            )
        data, in_tok, out_tok = build_sandbox_completion(
            comp.messages, model_served, prompt_tokens=comp.tokens_in_sent
        )
        timings["upstream_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        total_ms = (time.perf_counter() - req_start) * 1000
        cost_base, cost_actual = calculate_costs(
            body.model, model_served, tokens_in_orig, in_tok, out_tok
        )
        background_tasks.add_task(
            _finalize_and_persist, ctx, provider=provider, model_served=model_served,
            status_code=200, stream_completed=True, tokens_in_sent=in_tok, tokens_out=out_tok,
            ttft_ms=total_ms, total_ms=total_ms, finish_reasons=["stop"], completion=data,
        )
        return JSONResponse(
            status_code=200, content=data,
            headers=_headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                             saved_usd=max(0.0, cost_base - cost_actual)),
        )

    assert provider_key is not None
    if provider == "anthropic" and custom_upstream is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Native Anthropic /v1/messages is not yet supported in Live BYOK; "
                "provide an OpenAI-compatible X-Upstream-URL (e.g. OpenRouter)."
            ),
        )
    try:
        target_url, pinned_ip = await resolve_live_target(provider, custom_upstream)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        provider, model_served, breaker = await request.app.state.circuit_breakers.acquire_target(
            provider, model_served, upstream_host=upstream_host or None
        )
    except CircuitOpenError as exc:
        raise HTTPException(
            status_code=503, detail=str(exc), headers={"Retry-After": str(exc.retry_after_s)}
        ) from exc

    try:
        reservation = await reserve_daily_budget(
            redis_client,
            auth,
            est_cost_usd,
            db_spent_usd=db_spent_usd,
            snapshot_date=budget_snapshot_date,
            session_factory=session_factory,
        )
    except asyncio.CancelledError:
        breaker.release_probe_nowait()
        raise
    except BaseException:
        await breaker.release_probe()
        raise
    ctx["budget_reservation"] = reservation
    if reservation is not None:
        ctx["accounting_date"] = reservation[0]
    client = _http_client(request, pinned_ip=pinned_ip)
    payload = {
        **body.model_dump(exclude_none=True),
        "model": model_served,
        "messages": comp.messages,
    }
    t0 = time.perf_counter()

    async def _release_reservation() -> None:
        await _settle_budget(ctx, status_code=500, stream_completed=False, cost_actual=0.0)

    if body.stream:
        m = StreamMetrics(model_served=model_served, input_tokens=comp.tokens_in_sent)
        try:
            status_code, out = await open_live_stream(
                client, breaker, payload=payload, api_key=provider_key, target_url=target_url,
                pinned_ip=pinned_ip, metrics=m, request_start=req_start,
            )
        except UpstreamError as exc:
            await _release_reservation()
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        except BaseException:
            await _release_reservation()
            raise
        stream_saved_usd = 0.0
        if status_code < 400:
            cb, ca = calculate_costs(
                body.model, model_served, tokens_in_orig, comp.tokens_in_sent, 0
            )
            stream_saved_usd = max(0.0, cb - ca)
        hdr = _headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                       saved_usd=stream_saved_usd, stream=not isinstance(out, dict))
        if isinstance(out, dict):
            await _release_reservation()
            return JSONResponse(status_code=status_code, content=out, headers=hdr)
        return StreamingResponse(
            _wrap_live_stream(out, ctx, status_code=status_code, metrics=m),
            status_code=status_code, media_type="text/event-stream", headers=hdr,
            background=_stream_bg(ctx, req_start=req_start, upstream_start=t0,
                                  provider=provider, status_code=status_code, metrics=m),
        )

    try:
        status_code, data = await execute_live_json(
            client, breaker, payload=payload, api_key=provider_key,
            target_url=target_url, pinned_ip=pinned_ip,
        )
    except UpstreamError as exc:
        await _release_reservation()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except BaseException:
        await _release_reservation()
        raise

    timings["upstream_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    total_ms = (time.perf_counter() - req_start) * 1000
    resp_model = data.get("model") if isinstance(data.get("model"), str) else model_served
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = usage.get("prompt_tokens")
    out_tok = usage.get("completion_tokens")
    in_tok = int(in_tok) if isinstance(in_tok, int) else comp.tokens_in_sent
    out_tok = int(out_tok) if isinstance(out_tok, int) else 0
    reasons = [
        c["finish_reason"] for c in data.get("choices", [])
        if isinstance(c, dict) and isinstance(c.get("finish_reason"), str)
    ] or ["stop"]
    saved_usd = 0.0
    if status_code < 400:
        cb, ca = calculate_costs(body.model, resp_model, tokens_in_orig, in_tok, out_tok)
        saved_usd = max(0.0, cb - ca)
    background_tasks.add_task(
        _finalize_and_persist, ctx, provider=provider, model_served=resp_model,
        status_code=status_code, stream_completed=True, tokens_in_sent=in_tok, tokens_out=out_tok,
        ttft_ms=total_ms, total_ms=total_ms, finish_reasons=reasons, completion=data,
    )
    return JSONResponse(
        status_code=status_code, content=data,
        headers=_headers(ctx, model=resp_model, saved_tok=comp.tokens_saved, saved_usd=saved_usd),
    )

```

### backend/benchmarks/results.json
```json
{
  "timestamp": "2026-12-28T13:41:26.023013+00:00",
  "mode": "remote:http://backend:8000",
  "embedder_mode": "fastembed",
  "profile": "balanced",
  "model_requested": "gpt-4o",
  "total_requests": 100,
  "cache": {
    "l1_hits": 20,
    "l1_hit_rate_pct": 20.0,
    "l1_repeat_recall_pct": 100.0,
    "l2_hits": 16,
    "l2_hit_rate_pct": 16.0,
    "l2_paraphrase_recall_pct": 88.89,
    "total_hit_rate_pct": 36.0,
    "misses": 64
  },
  "routing": {
    "fast_count": 27,
    "frontier_count": 37,
    "fast_pct_of_misses": 42.19,
    "frontier_pct_of_misses": 57.81,
    "escalated_count": 2
  },
  "tokens": {
    "in_orig": 4316,
    "in_sent": 3167,
    "saved": 1149,
    "reduction_pct": 26.62
  },
  "cost_usd": {
    "baseline": 0.05561,
    "actual": 0.024882,
    "saved": 0.030728,
    "reduction_pct": 55.26
  },
  "overhead_ms": {
    "mean": 18.15,
    "p50": 13.72,
    "p95": 48.36,
    "p99": 59.42
  },
  "pii_redaction": {
    "secrets_injected": 12,
    "redactions_detected": 12,
    "recall_pct": 100.0
  }
}

```

### backend/benchmarks/run_benchmark.py
```py
"""Reproducible 100-request end-to-end benchmark for Bifrost v2.

Usage:
    python benchmarks/run_benchmark.py --local
    python benchmarks/run_benchmark.py --url http://localhost:8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

RESULTS_PATH = Path(__file__).resolve().parent / "results.json"


class _FakeRedis:
    """Minimal async Redis fake for --local in-process benchmark runs."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, list[tuple[str, float]]] = {}

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        bucket = dict(self.zsets.get(key, []))
        bucket.update(mapping)
        self.zsets[key] = sorted(bucket.items(), key=lambda item: item[1])
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        items = self.zsets.get(key, [])
        n = len(items)
        s = n + start if start < 0 else start
        e = n + end if end < 0 else end
        if s < 0:
            s = 0
        if e >= n:
            e = n - 1
        if s > e or not items:
            return 0
        removed = e - s + 1
        self.zsets[key] = items[:s] + items[e + 1 :]
        return removed

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        items = list(reversed(self.zsets.get(key, [])))
        stop = None if end == -1 else end + 1
        return [k for k, _ in items[start:stop]]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


@dataclass(frozen=True)
class WorkloadItem:
    bucket: str
    content: str
    expected_redactions: int = 0


def build_workload() -> list[WorkloadItem]:
    """Build a deterministic 100-request mixed gateway workload."""
    simple_qa = [
        "What is the capital of France?",
        "What is the chemical symbol for gold?",
        "Convert 5 kilometers to miles rounded to two decimals.",
        "What does HTTP status code 429 mean?",
        "Who wrote Pride and Prejudice?",
        "How do I reverse a Python list without mutating it?",
        "What is the freezing point of water in Celsius?",
        "List three synonyms for reliable.",
        "Spell out the acronym CORS.",
        "What SQL keyword removes duplicate rows?",
        "How do I format a float to two decimals in a Python f-string?",
        "Translate to Spanish: 'Good morning, how are you?'",
        "Summarize in one line: Team sync moved from 10am to 2pm Thursday.",
        "Classify sentiment (positive/neutral/negative): 'The dashboard feels snappy!'",
        "What git command renames a local branch?",
        "What is the boiling point of water in Fahrenheit?",
        "Convert this cron expression to plain English: '0 9 * * 1-5'.",
        "Explain the difference between 401 and 403 in one sentence.",
    ]

    complex_prompts = [
        "Design a multi-region active-active payment ledger with idempotency keys, "
        "strong auditability, and failover under split-brain partitions.",
        "Derive step-by-step the expected number of coin tosses to see two consecutive "
        "heads using a Markov chain and verify edge cases.",
        "Write a formal proof of Dijkstra's algorithm correctness with non-negative "
        "weights and show a counterexample with negative edges.",
        "Perform a security threat model for SSRF bypasses via DNS rebinding, "
        "IPv6-mapped IPv4, and CGNAT 100.64.0.0/10 ranges.",
        "Diagnose this deadlock and provide a safe fix with regression invariants:\n"
        "```python\nasync def fetch(lock, cache, k):\n"
        "    async with lock:\n"
        "        if k not in cache:\n"
        "            cache[k] = await fetch(lock, cache, 'parent')\n"
        "    return cache[k]\n```",
        "Architect a globally distributed sliding-window rate limiter handling "
        "2M req/s under Redis cluster partitions with graceful degradation.",
        "Prove amortized O(1) cost of dynamic array doubling using the potential "
        "method and compare growth factor 1.5 vs 2.0.",
        "Evaluate how JWT algorithm confusion (RS256 to HS256) lets attackers forge "
        "tokens and design layered verification controls.",
        "Compare LSM-tree write amplification vs B-tree page splits for a 1M writes/s "
        "observability trace ingestion service.",
        "Derive the closed-form solution for T(n) = 2T(n/2) + n log n by induction.",
        "Analyze why checking balance and updating in two READ COMMITTED queries "
        "allows double-spend lost updates and compare three SQL fixes.",
        "Design a multi-tenant semantic cache isolating tenant embeddings while "
        "staying strictly under 512 MB RAM using bounded LRU eviction.",
        "Diagnose why HTTP/2 :authority conflicts with a Host header during TLS SNI "
        "IP pinning and describe the safe HTTP/1.1 transport workaround.",
        "Prove the max-flow min-cut theorem using residual graphs and augmenting paths.",
        "Explain Raft majority quorum safety invariants and how randomized election "
        "timeouts resolve split votes during network partitions.",
        "Evaluate how prompt injection in retrieved documents exfiltrates secrets "
        "via Markdown image URLs and propose defense-in-depth mitigations.",
    ]

    verbose_specs = [
        ("reverse proxy", "how Nginx buffers slow mobile clients and terminates TLS"),
        ("database indexing", "when a Postgres B-tree index outperforms a GIN index"),
        ("connection pooling", "why PgBouncer prevents Postgres backend exhaustion"),
        ("circuit breakers", "how half-open probes stop cascading 503 retry storms"),
        ("sliding window rate limiting", "why Redis Lua scripts keep RPM caps atomic"),
        ("zero-downtime migrations", "splitting NOT NULL adds into expand and contract steps"),
        ("TLS certificate pinning", "why custom IP pinning breaks HTTP/2 :authority"),
        ("JWT revocation", "trading stateless verification for short TTLs and denylists"),
        ("SSE streaming", "flushing token deltas cleanly with X-Accel-Buffering off"),
        ("vector search", "choosing HNSW ef_search for 384-dim cosine recall under 20ms"),
        ("Kubernetes probes", "separating /health/live from /health/ready during cold starts"),
        ("observability traces", "correlating span timings across cache, router, and upstream"),
        ("object storage lifecycle", "tiering cold audit logs from SSD Postgres to R2"),
        ("prompt injection defense", "isolating untrusted retrieved snippets from tool schemas"),
        ("memory budgets", "keeping single-worker Python ML services below 512 MB RSS"),
        ("API versioning", "rolling out breaking JSON schemas safely without dropping callers"),
    ]
    verbose_items = [
        WorkloadItem(
            bucket="verbose_compression",
            content=(
                "Hey there, I really hope you are having a wonderful day! "
                "I was just wondering if you could possibly please take a quick moment "
                f"to kindly explain {topic} — specifically {detail} — if you don't mind "
                "at all. Basically, I just want a very clear, straightforward summary. "
                "Please keep it simple and easy to understand for me.   \n\n   "
                "I truly appreciate your time and help! Thank you so much in advance, "
                "thanks again!"
                + ("  Please make sure your answer is concise and practical." * 3)
            ),
        )
        for topic, detail in verbose_specs
    ]

    # 20 exact repeats (12 simple + 8 complex) to exercise L1 exact cache.
    l1_repeats = [
        WorkloadItem(bucket="l1_exact", content=text)
        for text in (simple_qa[:12] + complex_prompts[:8])
    ]

    # 18 close paraphrases of simple QA prompts to exercise L2 semantic cache.
    l2_paraphrases = [
        "Tell me the capital city of France?",
        "What is gold's chemical symbol?",
        "Convert 5 km to miles rounded to 2 decimals.",
        "What does HTTP 429 status code mean?",
        "Who is the author of Pride and Prejudice?",
        "How can I reverse a list in Python without modifying it?",
        "What temperature does water freeze at in Celsius?",
        "Give me 3 synonyms for the word reliable.",
        "What does the acronym CORS stand for?",
        "Which SQL keyword removes duplicate rows?",
        "How do I format a float to 2 decimal places using Python f-strings?",
        "Translate 'Good morning, how are you?' into Spanish.",
        "Summarize in one sentence: Team sync moved from 10am to 2pm on Thursday.",
        "Classify the sentiment (positive/neutral/negative): 'The dashboard feels snappy!'",
        "Which git command lets me rename a local branch?",
        "At what temperature in Fahrenheit does water boil?",
        "Explain this cron expression in plain English: '0 9 * * 1-5'.",
        "Explain the difference between HTTP 401 and 403 in one sentence.",
    ]

    # 12 PII/secret prompts (1 synthetic secret or PII entity per prompt = 12 injected).
    # Synthetic, invalid placeholder credentials constructed dynamically at runtime.
    openai_tok = "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
    anthropic_tok = "sk-" + "ant-" + "api03-" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
    gemini_tok = "AIza" + "SyA1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q"
    groq_tok = "gsk_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEFGH"
    aws_tok = "AKIA" + "IOSFODNN7EXAMPLE"
    jwt_tok = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IlRlc3QifQ."
        "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    )
    pii_items = [
        WorkloadItem("pii_redaction", f"Check why key {openai_tok} returned 401.", 1),
        WorkloadItem("pii_redaction", f"Is this token valid: {anthropic_tok} ?", 1),
        WorkloadItem("pii_redaction", f"Rotate credential {gemini_tok} in staging.", 1),
        WorkloadItem("pii_redaction", f"Audit leak containing {groq_tok} immediately.", 1),
        WorkloadItem("pii_redaction", f"Found {aws_tok} committed in config file.", 1),
        WorkloadItem("pii_redaction", f"Decode header of JWT {jwt_tok}.", 1),
        WorkloadItem("pii_redaction", "Send invoice copy to alice.smith@example.org.", 1),
        WorkloadItem("pii_redaction", "Notify ops lead at bob.jones@acme.test today.", 1),
        WorkloadItem("pii_redaction", "Call customer support at +1-415-555-0192.", 1),
        WorkloadItem("pii_redaction", "Verify callback number (212) 555-0147.", 1),
        WorkloadItem("pii_redaction", "Mask test card 4532015112830366 before logging.", 1),
        WorkloadItem("pii_redaction", "Do not store card 4111-1111-1111-1111 in cache.", 1),
    ]

    workload = (
        [WorkloadItem("simple_qa", text) for text in simple_qa]
        + [WorkloadItem("complex", text) for text in complex_prompts]
        + verbose_items
        + l1_repeats
        + [WorkloadItem("l2_paraphrase", text) for text in l2_paraphrases]
        + pii_items
    )
    assert len(workload) == 100, f"Expected 100 workload items, got {len(workload)}"
    return workload


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 2)


async def _run_requests(
    client: httpx.AsyncClient,
    workload: list[WorkloadItem],
    *,
    profile: str,
    model: str,
    api_key: str | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    headers = {"X-Bifrost-Profile": profile}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    records: list[dict[str, Any]] = []
    pii_injected = 0
    pii_detected = 0

    for item in workload:
        t0 = time.perf_counter()
        resp = await client.post(
            "/v1/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": item.content}],
                "stream": False,
            },
            headers=headers,
        )
        wall_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            raise RuntimeError(
                f"Benchmark request failed ({item.bucket}): "
                f"status={resp.status_code} body={resp.text[:300]}"
            )
        rh = resp.headers
        redactions = int(rh.get("X-Bifrost-Redactions", "0"))
        if item.expected_redactions > 0:
            pii_injected += item.expected_redactions
            pii_detected += min(item.expected_redactions, redactions)

        records.append(
            {
                "bucket": item.bucket,
                "trace_id": rh.get("X-Bifrost-Trace-Id", ""),
                "cache_status": rh.get("X-Bifrost-Cache", "MISS"),
                "model_served": rh.get("X-Bifrost-Model-Served", model),
                "escalated": rh.get("X-Bifrost-Escalated", "false").lower() == "true",
                "tokens_saved": int(rh.get("X-Bifrost-Tokens-Saved", "0")),
                "cost_saved_usd": float(rh.get("X-Bifrost-Cost-Saved-Usd", "0")),
                "overhead_ms": float(rh.get("X-Bifrost-Overhead-Ms", f"{wall_ms:.2f}")),
                "redactions": redactions,
                "complexity_score": (
                    float(rh["X-Bifrost-Complexity-Score"])
                    if "X-Bifrost-Complexity-Score" in rh
                    else None
                ),
                "similarity": (
                    float(rh["X-Bifrost-Similarity"])
                    if "X-Bifrost-Similarity" in rh
                    else None
                ),
            }
        )
    return records, pii_injected, pii_detected


def _summarize(
    records: list[dict[str, Any]],
    *,
    mode: str,
    profile: str,
    model: str,
    embedder_mode: str,
    pii_injected: int,
    pii_detected: int,
    tokens_in_orig: int,
    tokens_in_sent: int,
    cost_baseline_usd: float,
    cost_actual_usd: float,
) -> dict[str, Any]:
    total = len(records)
    l1_hits = sum(1 for r in records if r["cache_status"] == "L1_EXACT")
    l2_hits = sum(1 for r in records if r["cache_status"] == "L2_SEMANTIC")
    misses = [r for r in records if r["cache_status"] not in ("L1_EXACT", "L2_SEMANTIC")]
    fast_routes = sum(
        1 for r in misses if r["model_served"] != model
    )
    frontier_routes = len(misses) - fast_routes
    escalated = sum(1 for r in misses if r["escalated"])
    overheads = [r["overhead_ms"] for r in records]

    tokens_saved = max(0, tokens_in_orig - tokens_in_sent)
    token_reduction_pct = (tokens_saved / tokens_in_orig * 100.0) if tokens_in_orig else 0.0
    cost_saved = max(0.0, cost_baseline_usd - cost_actual_usd)
    cost_reduction_pct = (cost_saved / cost_baseline_usd * 100.0) if cost_baseline_usd else 0.0
    pii_recall_pct = (pii_detected / pii_injected * 100.0) if pii_injected else 100.0

    l2_probe_total = sum(1 for r in records if r["bucket"] == "l2_paraphrase")
    l2_probe_hits = sum(
        1
        for r in records
        if r["bucket"] == "l2_paraphrase" and r["cache_status"] in ("L1_EXACT", "L2_SEMANTIC")
    )
    l1_probe_total = sum(1 for r in records if r["bucket"] == "l1_exact")
    l1_probe_hits = sum(
        1 for r in records if r["bucket"] == "l1_exact" and r["cache_status"] == "L1_EXACT"
    )

    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "mode": mode,
        "embedder_mode": embedder_mode,
        "profile": profile,
        "model_requested": model,
        "total_requests": total,
        "cache": {
            "l1_hits": l1_hits,
            "l1_hit_rate_pct": round(l1_hits / total * 100.0, 2),
            "l1_repeat_recall_pct": round(
                l1_probe_hits / l1_probe_total * 100.0 if l1_probe_total else 0.0, 2
            ),
            "l2_hits": l2_hits,
            "l2_hit_rate_pct": round(l2_hits / total * 100.0, 2),
            "l2_paraphrase_recall_pct": round(
                l2_probe_hits / l2_probe_total * 100.0 if l2_probe_total else 0.0, 2
            ),
            "total_hit_rate_pct": round((l1_hits + l2_hits) / total * 100.0, 2),
            "misses": len(misses),
        },
        "routing": {
            "fast_count": fast_routes,
            "frontier_count": frontier_routes,
            "fast_pct_of_misses": round(
                fast_routes / len(misses) * 100.0 if misses else 0.0, 2
            ),
            "frontier_pct_of_misses": round(
                frontier_routes / len(misses) * 100.0 if misses else 0.0, 2
            ),
            "escalated_count": escalated,
        },
        "tokens": {
            "in_orig": tokens_in_orig,
            "in_sent": tokens_in_sent,
            "saved": tokens_saved,
            "reduction_pct": round(token_reduction_pct, 2),
        },
        "cost_usd": {
            "baseline": round(cost_baseline_usd, 6),
            "actual": round(cost_actual_usd, 6),
            "saved": round(cost_saved, 6),
            "reduction_pct": round(cost_reduction_pct, 2),
        },
        "overhead_ms": {
            "mean": round(float(np.mean(overheads)), 2) if overheads else 0.0,
            "p50": _percentile(overheads, 50),
            "p95": _percentile(overheads, 95),
            "p99": _percentile(overheads, 99),
        },
        "pii_redaction": {
            "secrets_injected": pii_injected,
            "redactions_detected": pii_detected,
            "recall_pct": round(pii_recall_pct, 2),
        },
    }


def _print_markdown(report: dict[str, Any]) -> None:
    c = report["cache"]
    r = report["routing"]
    t = report["tokens"]
    cost = report["cost_usd"]
    oh = report["overhead_ms"]
    pii = report["pii_redaction"]

    print("\n| Metric | Value |")
    print("| :--- | :--- |")
    print(f"| Mode / Profile / Model | `{report['mode']}` / `{report['profile']}` / "
          f"`{report['model_requested']}` |")
    print(f"| Embedder | `{report['embedder_mode']}` |")
    print(f"| Total Requests | {report['total_requests']} |")
    print(f"| L1 Exact Cache Hits | {c['l1_hits']} ({c['l1_hit_rate_pct']:.1f}% overall, "
          f"{c['l1_repeat_recall_pct']:.1f}% repeat recall) |")
    print(f"| L2 Semantic Cache Hits | {c['l2_hits']} ({c['l2_hit_rate_pct']:.1f}% overall, "
          f"{c['l2_paraphrase_recall_pct']:.1f}% paraphrase recall) |")
    print(f"| Total Cache Hit Rate | {c['total_hit_rate_pct']:.1f}% |")
    print(f"| Routing (Fast / Frontier) | {r['fast_count']} ({r['fast_pct_of_misses']:.1f}%) / "
          f"{r['frontier_count']} ({r['frontier_pct_of_misses']:.1f}%) "
          f"(escalated: {r['escalated_count']}) |")
    print(f"| Input Token Reduction | {t['saved']:,} saved / {t['in_orig']:,} orig "
          f"({t['reduction_pct']:.1f}%) |")
    print(f"| Simulated Cost Reduction | ${cost['saved']:.6f} saved "
          f"(${cost['actual']:.6f} vs ${cost['baseline']:.6f}, {cost['reduction_pct']:.1f}%) |")
    print(f"| Gateway Overhead (P50 / P95 / P99) | {oh['p50']:.2f} ms / {oh['p95']:.2f} ms / "
          f"{oh['p99']:.2f} ms |")
    print(f"| PII Redaction Recall | {pii['redactions_detected']}/{pii['secrets_injected']} "
          f"({pii['recall_pct']:.1f}%) |")


async def run_local(profile: str, model: str) -> dict[str, Any]:
    from sqlalchemy import select

    from app.config import Settings
    from app.db.models import RequestLog
    from app.main import create_app
    from app.pipeline.cache import SemanticCache
    from app.pipeline.embedder import EmbeddingEngine

    workload = build_workload()
    use_test_embedder = os.getenv("BIFROST_TEST_EMBEDDER") == "1"

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "bench.db"
        cfg = Settings(
            _env_file=None,
            ENV="benchmark",
            DATABASE_URL=f"sqlite+aiosqlite:///{db_path}",
            REDIS_URL="redis://localhost:6379/0",
            SANDBOX_MODE=True,
            LOG_LEVEL="ERROR",
        )
        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            fake_redis = _FakeRedis()
            app.state.redis = fake_redis
            app.state.embedder = await EmbeddingEngine.create(
                use_test_fallback=use_test_embedder
            )
            app.state.cache = SemanticCache(
                redis_client=fake_redis,
                embedder=app.state.embedder,
            )
            app.state.sandbox_stream_delay_s = 0.0
            embedder_mode = app.state.embedder.mode

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://benchmark"
            ) as client:
                records, pii_inj, pii_det = await _run_requests(
                    client, workload, profile=profile, model=model
                )

            # Give background telemetry tasks a brief window to flush.
            await asyncio.sleep(0.05)
            async with app.state.session_factory() as session:
                logs = (await session.execute(select(RequestLog))).scalars().all()
                tokens_in_orig = sum(log.tokens_in_orig for log in logs)
                tokens_in_sent = sum(log.tokens_in_sent for log in logs)
                cost_baseline = sum(log.cost_baseline_usd for log in logs)
                cost_actual = sum(log.cost_actual_usd for log in logs)

    return _summarize(
        records,
        mode="local_sandbox_asgi",
        profile=profile,
        model=model,
        embedder_mode=embedder_mode,
        pii_injected=pii_inj,
        pii_detected=pii_det,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        cost_baseline_usd=cost_baseline,
        cost_actual_usd=cost_actual,
    )


async def run_remote(url: str, profile: str, model: str, api_key: str | None) -> dict[str, Any]:
    from app.pipeline.pricing import count_messages_tokens

    workload = build_workload()
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(base_url=url.rstrip("/"), timeout=60.0) as client:
        status_resp = await client.get("/api/system/status", headers=headers)
        embedder_mode = (
            status_resp.json().get("embedder_mode", "unknown")
            if status_resp.status_code == 200
            else "unknown"
        )
        records, pii_inj, pii_det = await _run_requests(
            client, workload, profile=profile, model=model, api_key=api_key
        )

        tokens_in_orig = sum(
            count_messages_tokens([{"role": "user", "content": item.content}])
            for item in workload
        )
        tokens_saved = sum(r["tokens_saved"] for r in records)
        tokens_in_sent = max(0, tokens_in_orig - tokens_saved)

        cost_baseline = 0.0
        cost_actual = 0.0
        for rec in records:
            trace_resp = await client.get(f"/api/requests/{rec['trace_id']}", headers=headers)
            if trace_resp.status_code == 200:
                detail = trace_resp.json()
                cost_baseline += float(detail.get("cost_baseline_usd", 0.0))
                cost_actual += float(detail.get("cost_actual_usd", 0.0))

    return _summarize(
        records,
        mode=f"remote:{url}",
        profile=profile,
        model=model,
        embedder_mode=embedder_mode,
        pii_injected=pii_inj,
        pii_detected=pii_det,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        cost_baseline_usd=cost_baseline,
        cost_actual_usd=cost_actual,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Bifrost v2 100-request benchmark.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--local", action="store_true", help="Run in-process via ASGI transport.")
    group.add_argument("--url", type=str, help="Base URL of a running Bifrost gateway.")
    parser.add_argument("--profile", type=str, default="balanced")
    parser.add_argument("--model", type=str, default="gpt-4o")
    parser.add_argument("--api-key", type=str, default=None)
    parser.add_argument("--output", type=Path, default=RESULTS_PATH)
    args = parser.parse_args()

    if args.local:
        report = asyncio.run(run_local(args.profile, args.model))
    else:
        report = asyncio.run(run_remote(args.url, args.profile, args.model, args.api_key))

    _print_markdown(report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote benchmark report to {args.output}")


if __name__ == "__main__":
    main()

```

### backend/Dockerfile
```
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

ARG PRELOAD_MODELS=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HF_HOME="/app/.cache/fastembed" \
    FASTEMBED_CACHE_PATH="/app/.cache/fastembed" \
    TIKTOKEN_CACHE_DIR="/app/.cache/tiktoken"

RUN groupadd --gid 10001 bifrost && \
    useradd --uid 10001 --gid bifrost --create-home --shell /usr/sbin/nologin bifrost

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=bifrost:bifrost pyproject.toml ./
COPY --chown=bifrost:bifrost app ./app
RUN mkdir -p /app/.cache/fastembed /app/.cache/tiktoken && \
    if [ "$PRELOAD_MODELS" = "true" ]; then \
      python -c "from fastembed import TextEmbedding; import tiktoken; \
TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed', threads=2); \
tiktoken.get_encoding('o200k_base'); \
tiktoken.get_encoding('cl100k_base')"; \
    fi && \
    chown -R bifrost:bifrost /app

USER bifrost

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-server-header"]

```

### backend/ml/train_router.py
```py
"""Train and export the Bifrost v2 ONNX complexity router.

Usage (from backend/ with optional ml dependencies installed):
    pip install -e ".[ml]"
    python ml/train_router.py

Outputs:
    backend/app/ml/router.onnx
    backend/app/ml/router_meta.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.pipeline.embedder import EMBEDDING_DIM, MODEL_NAME, _hash_embed  # noqa: E402
from app.pipeline.router import (  # noqa: E402
    ESCALATION_MARGIN,
    FEATURE_VERSION,
    PROFILE_THRESHOLDS,
    STRUCTURAL_FEATURE_NAMES,
    TOTAL_FEATURE_DIM,
    build_feature_vector,
)

DEFAULT_OUTPUT_DIR = BACKEND_ROOT / "app" / "ml"
SEED = 42
MAX_ONNX_BYTES = 5 * 1024 * 1024


def _msg(text: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": text}]


def _multi_turn(u1: str, a1: str, u2: str) -> list[dict[str, str]]:
    return [
        {"role": "user", "content": u1},
        {"role": "assistant", "content": a1},
        {"role": "user", "content": u2},
    ]


def build_dataset() -> (
    tuple[list[list[dict[str, str]]], list[int], list[str], list[str]]
):
    """Build a balanced, diverse 624-sample dataset (312 fast, 312 frontier).

    Returns (messages_list, labels, categories, groups) where `groups` ties all
    template variations of the same underlying source item together so train/test
    and CV splits never leak templated siblings across folds.
    """
    samples: list[tuple[list[dict[str, str]], int, str, str]] = []

    # ---- SIMPLE / FAST (label 0): 5 categories x 48 samples = 240 ----
    qa_pairs = [
        ("capital of France", "Paris"),
        ("capital of Japan", "Tokyo"),
        ("capital of Canada", "Ottawa"),
        ("capital of Brazil", "Brasilia"),
        ("capital of Australia", "Canberra"),
        ("chemical symbol for gold", "Au"),
        ("chemical symbol for iron", "Fe"),
        ("chemical symbol for sodium", "Na"),
        ("freezing point of water in Celsius", "0"),
        ("boiling point of water in Fahrenheit", "212"),
        ("number of continents on Earth", "7"),
        ("number of planets in the solar system", "8"),
        ("speed of light in vacuum rounded", "3e8"),
        ("who wrote Hamlet", "Shakespeare"),
        ("who wrote Pride and Prejudice", "Austen"),
        ("who painted the Mona Lisa", "da Vinci"),
    ]
    qa_templates = [
        "What is the {topic}?",
        "Quick question: tell me the {topic} in one sentence.",
        "Can you remind me what the {topic} is?",
    ]
    for idx, (topic, _) in enumerate(qa_pairs):
        group_id = f"qa:{idx}"
        for tmpl in qa_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 0, "qa", group_id))

    summary_texts = [
        "Team sync moved from 10am to 2pm Thursday because Sara is traveling.",
        "Our Q3 release ships dark mode, faster search, and CSV export on Friday.",
        "The package arrived damaged with a cracked lid; customer requested a refund.",
        "Server restarted cleanly after the config update with zero dropped requests.",
        "Book club picked Dune for next month and will meet at Maya's house.",
        "We decided to keep Postgres for billing and revisit archiving next quarter.",
        "Dental appointment confirmed for May 14 at 9:30 AM with Dr. Patel.",
        "Onboarding checklist now includes laptop setup, Slack invite, and VPN key.",
        "Lunch order includes three veggie wraps, two turkey clubs, and sparkling water.",
        "The webinar covers caching basics and ends with a ten minute Q&A session.",
        "Flight 412 is delayed by forty minutes due to heavy fog at the origin airport.",
        "Quarterly survey shows faster support replies drove higher customer scores.",
        "New gym hours start Monday: open 6 AM to 10 PM weekdays and 8 AM weekends.",
        "Draft blog post announces mobile offline mode and includes two short demos.",
        "Printer on floor three is out of cyan toner; IT ordered a replacement cartridge.",
        "Workshop notes list three goals: clear docs, fewer alerts, and quicker deploys.",
    ]
    summary_templates = [
        "Summarize this in one short line: {text}",
        "Give a brief TL;DR of the following note: {text}",
        "Condense this update into two bullet points: {text}",
    ]
    for idx, text in enumerate(summary_texts):
        group_id = f"summarization:{idx}"
        for tmpl in summary_templates:
            samples.append(
                (_msg(tmpl.format(text=text)), 0, "summarization", group_id)
            )

    translations = [
        ("Good morning, how are you?", "Spanish"),
        ("Where is the nearest train station?", "French"),
        ("Thank you for your help today.", "German"),
        ("Please send the invoice by Friday.", "Italian"),
        ("I would like a cup of green tea.", "Japanese"),
        ("The meeting starts in fifteen minutes.", "Portuguese"),
        ("Happy birthday and best wishes!", "Spanish"),
        ("Excuse me, is this seat taken?", "French"),
        ("We are closed on national holidays.", "Dutch"),
        ("Please call me when you arrive.", "Swedish"),
        ("This report looks ready to share.", "Polish"),
        ("Could you repeat that more slowly?", "Korean"),
        ("Have a safe trip home tonight.", "Spanish"),
        ("Turn left at the second traffic light.", "German"),
        ("The Wi-Fi password is on the whiteboard.", "French"),
        ("See you tomorrow morning at nine.", "Japanese"),
    ]
    tr_templates = [
        "Translate to {lang}: '{phrase}'",
        "How do you say '{phrase}' in {lang}?",
        "Provide a natural {lang} translation for: {phrase}",
    ]
    for idx, (phrase, lang) in enumerate(translations):
        group_id = f"translation:{idx}"
        for tmpl in tr_templates:
            samples.append(
                (
                    _msg(tmpl.format(lang=lang, phrase=phrase)),
                    0,
                    "translation",
                    group_id,
                )
            )

    cls_items = [
        "I love how snappy this new dashboard feels!",
        "My order has been stuck in processing for two weeks.",
        "Can I update the billing address on invoice #1042?",
        "Win a free gift card now by clicking this urgent link!",
        "The export button throws a blank screen on Safari.",
        "Thanks for fixing the typo so quickly, appreciate it.",
        "Where do I download my annual tax receipt?",
        "Stop calling me about extended car warranties.",
        "Battery life improved a lot after the latest update.",
        "Payment failed twice even though my card is valid.",
        "Do you offer student discounts for annual plans?",
        "Great customer service from Alex on chat today.",
        "Reset link expired before I opened my inbox.",
        "Congratulations! You were selected for an exclusive prize!",
        "Feature request: add keyboard shortcuts for tagging.",
        "This app crashes every time I upload a photo.",
    ]
    cls_templates = [
        "Classify the sentiment (positive/neutral/negative): '{text}'",
        "Label this message as billing, bug, praise, or spam: '{text}'",
        "Tag the primary customer intent in one word: '{text}'",
    ]
    for idx, item in enumerate(cls_items):
        group_id = f"classification:{idx}"
        for tmpl in cls_templates:
            samples.append(
                (_msg(tmpl.format(text=item)), 0, "classification", group_id)
            )

    rewrite_items = [
        "fix grammer: she dont like going to the store yesterday",
        "turn into a polite email subject: need those slides asap",
        "suggest a short title for a note about weekly meal prep",
        "convert these items to a comma list: apples bananas pears",
        "format this phone number nicely: 4155550192",
        "capitalize properly: introduction to python dictionaries",
        "extract the date from: Party happens on October 12th.",
        "extract the email from: Reach Jen at jen@example.org soon.",
        "rewrite casually: I am unable to attend the luncheon.",
        "rewrite formally: hey can we push the call to later?",
        "list three synonyms for the word reliable",
        "give an antonym for the word scarce",
        "convert 5 kilometers to miles rounded to two decimals",
        "convert 98.6 Fahrenheit to Celsius",
        "spell out the acronym HTTP",
        "what day of the week comes three days after Tuesday?",
    ]
    rewrite_templates = [
        "{item}",
        "Quick helper task: {item}.",
        "Keep the answer short: {item}",
    ]
    for idx, item in enumerate(rewrite_items):
        group_id = f"formatting:{idx}"
        for tmpl in rewrite_templates:
            samples.append(
                (_msg(tmpl.format(item=item)), 0, "formatting", group_id)
            )

    # ---- COMPLEX / FRONTIER (label 1): 5 categories x 48 samples = 240 ----
    math_topics = [
        "expected number of tosses to see two consecutive heads using a Markov chain",
        "closed-form solution for the recurrence T(n) = 2T(n/2) + n log n via induction",
        "eigenvalues and orthogonal diagonalization of a 3x3 symmetric covariance matrix",
        "conditional probability of a rare disease given two independent false-positive tests",
        "constrained optimum of f(x, y, z) = xyz subject to x^2 + 2y^2 + 3z^2 = 6",
        "volume of the solid bounded by z = x^2 + y^2 and z = 4 - x^2 - y^2 in cylindrical coords",
        "variance of the hypergeometric distribution derived from indicator random variables",
        "number of derangements D(n) using inclusion-exclusion and its asymptotic limit",
        "minimum number of weighings with a balance scale to locate a counterfeit coin",
        "convergence radius and closed form for the power series sum n^2 x^n",
        "steady-state distribution of an M/M/c queue with finite buffer capacity K",
        "Nash equilibrium in a two-player asymmetric sealed-bid auction with uniform priors",
        "Laplace transform solution to y'' + 4y' + 4y = t e^(-2t) with y(0)=1, y'(0)=0",
        "Bayes optimal decision boundary between two multivariate Gaussians with unequal covs",
        "Chernoff bound on the tail probability of a sum of biased Bernoulli trials",
        "duality gap and KKT conditions for a convex quadratic program with linear constraints",
    ]
    math_templates = [
        "Derive step-by-step and rigorously justify the {topic}. Verify all edge cases.",
        "Solve this multi-step problem without skipping algebra: {topic}. "
        "Include a sanity check for small parameters.",
        "Prove the correctness of your formula for the {topic}, stating every assumption.",
    ]
    for idx, topic in enumerate(math_topics):
        group_id = f"math:{idx}"
        for tmpl in math_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "math", group_id))

    sysdesign_topics = [
        "multi-region active-active payment ledger with idempotency and strong auditability",
        "globally distributed sliding-window rate limiter handling 2M req/s under Redis partitions",
        "real-time collaborative document editor using CRDTs with offline conflict reconciliation",
        "event-sourced order fulfillment pipeline supporting saga compensation and replays",
        "log-structured merge-tree storage engine with tiered compaction and bloom filters",
        "high-throughput notification dispatcher with per-tenant backpressure and dead-letter "
        "queues",
        "multi-tenant semantic vector search service with online HNSW updates and strict isolation",
        "zero-downtime database sharding migration splitting hot tenant keys across 32 shards",
        "distributed cron scheduler guaranteeing at-least-once execution and lease fencing",
        "global feature flag control plane with streaming propagation under 200ms p99",
        "observability trace ingestion pipeline sampling tail latency errors at 1M spans/sec",
        "secure CI/CD ephemeral build runner fleet with sandbox isolation and supply-chain signing",
        "adaptive LLM gateway with circuit breakers, hedging, semantic caching, and token budgets",
        "ride-matching geospatial index balancing driver supply under sudden demand spikes",
        "video transcoding DAG orchestrator minimizing cold-start latency and spot preemption loss",
        "cross-cloud disaster recovery strategy meeting RPO < 30s and RTO < 2m with failover "
        "drills",
    ]
    sd_templates = [
        "Design a {topic}. Include architecture components, failure modes, consistency trade-offs, "
        "and capacity estimates.",
        "How would you architect a {topic}? Compare two competing designs and justify your "
        "storage, replication, and backpressure choices.",
    ]
    for idx, topic in enumerate(sysdesign_topics):
        group_id = f"system_design:{idx}"
        for tmpl in sd_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "system_design", group_id)
            )
        samples.append((
            _multi_turn(
                f"We need to design a {topic}.",
                "I can outline the control plane, data plane, and key invariants first.",
                "Now evaluate split-brain failover, tail-latency bottlenecks, and exact "
                "cost vs consistency trade-offs with concrete SLAs.",
            ),
            1,
            "system_design",
            group_id,
        ))

    debug_cases = [
        (
            "```python\nasync def fetch(lock, cache, k):\n"
            "    async with lock:\n"
            "        if k not in cache:\n"
            "            cache[k] = await fetch(lock, cache, 'parent')\n"
            "    return cache[k]\n```",
            "deadlock under concurrent cold-cache requests",
        ),
        (
            "```go\nfor _, item := range items {\n"
            "    go func() { results <- process(item) }()\n}\n```",
            "data race and stale closure capture across goroutines",
        ),
        (
            "```sql\nSELECT o.id FROM orders o WHERE o.tenant_id = $1 "
            "AND LOWER(o.email) LIKE '%@acme.com' ORDER BY o.created_at DESC LIMIT 50;\n```",
            "sequential scan regression after table grew to 120M rows",
        ),
        (
            "```python\nclass LRUCache:\n"
            "    def get(self, k):\n"
            "        v = self.data.pop(k)\n"
            "        self.data[k] = v\n"
            "        return v\n```",
            "memory leak from unbounded asyncio tasks holding references to LRUCache",
        ),
        (
            "```typescript\nuseEffect(() => {\n"
            "  const id = setInterval(() => setCount(count + 1), 1000);\n"
            "  return () => clearInterval(id);\n}, []);\n```",
            "stale state closure combined with batched React 18 strict-mode double mount",
        ),
        (
            "```python\ndef debit(session, acct_id, amt):\n"
            "    row = session.query(Account).get(acct_id)\n"
            "    if row.balance >= amt:\n"
            "        row.balance -= amt\n        session.commit()\n```",
            "double-spend lost update under READ COMMITTED isolation",
        ),
        (
            "```rust\nfn split_mut(s: &mut [i32], i: usize) -> (&mut i32, &mut i32) {\n"
            "    (&mut s[i], &mut s[i+1])\n}\n```",
            "borrow checker rejection and safe panic-free refactor using split_at_mut",
        ),
        (
            "```python\nhttpx_client = httpx.AsyncClient(http2=True)\n"
            "await httpx_client.post(f'https://{pinned_ip}/v1/chat', "
            "headers={'Host': orig_host})\n```",
            "HTTP/2 :authority mismatch and TLS SNI failure during IP pinning",
        ),
        (
            "```yaml\nreadinessProbe:\n  httpGet: {path: /health/ready, port: 8000}\n"
            "  initialDelaySeconds: 5\n  failureThreshold: 3\n```",
            "CrashLoopBackOff cascade during cold-start ONNX model download",
        ),
        (
            "```python\ndef gen():\n    try:\n        yield from stream()\n"
            "    finally:\n        breaker.record_success()\n```",
            "client disconnect falsely closing a HALF_OPEN circuit breaker",
        ),
        (
            "```sql\nBEGIN;\nUPDATE accounts SET bal = bal - 10 WHERE id = $1;\n"
            "UPDATE accounts SET bal = bal + 10 WHERE id = $2;\nCOMMIT;\n```",
            "AB-BA deadlock graph under concurrent opposing transfers",
        ),
        (
            "```python\ndef parse_json(text):\n"
            "    for i, ch in enumerate(text):\n"
            "        if ch == '{': decoder.raw_decode(text, i)\n```",
            "O(N^2) event-loop stall on adversarial payload of 50k opening braces",
        ),
        (
            "```c\nchar *buf = malloc(n + 1);\nmemcpy(buf, src, n);\n"
            "if (err) return NULL;\nfree(buf);\n```",
            "integer overflow in n+1 and memory leak on error branch",
        ),
        (
            "```python\nasync def worker(q):\n    while True:\n"
            "        item = await q.get()\n        await handle(item)\n"
            "        q.task_done()\n```",
            "silent queue hang when handle() raises CancelledError or ValueError",
        ),
        (
            "```js\napp.use((req, res, next) => {\n"
            "  const cacheKey = req.headers.host + req.url;\n"
            "  if (mem[cacheKey]) return res.send(mem[cacheKey]);\n  next();\n});\n```",
            "cache poisoning and cross-tenant data leak via unnormalized key",
        ),
        (
            "```python\ndef embed_batch(texts):\n"
            "    vecs = list(model.embed(texts))\n"
            "    return np.stack(vecs)\n```",
            "event-loop blocking and RSS spike on 512MB container under concurrency",
        ),
    ]
    dbg_templates = [
        "Diagnose this {issue}, explain the exact root cause, and provide a safe fix with "
        "regression test invariants:\n{snippet}",
        "Analyze why the following snippet exhibits a {issue}. Compare two remediation options "
        "and highlight edge cases:\n{snippet}",
    ]
    for idx, (snippet, issue) in enumerate(debug_cases):
        group_id = f"debugging:{idx}"
        for tmpl in dbg_templates:
            samples.append(
                (
                    _msg(tmpl.format(issue=issue, snippet=snippet)),
                    1,
                    "debugging",
                    group_id,
                )
            )
        samples.append((
            _multi_turn(
                f"We see a sporadic {issue} in production:\n{snippet}",
                "Let's trace concurrency ordering and resource lifetimes.",
                "Prove why the naive patch still fails under retries, then give the minimal "
                "correct fix.",
            ),
            1,
            "debugging",
            group_id,
        ))

    algo_topics = [
        "correctness of Dijkstra's algorithm with non-negative weights and failure on negative",
        "amortized O(1) cost of dynamic array doubling using the potential method",
        "NP-completeness of 3-SAT reduced to Hamiltonian Cycle with gadget construction",
        "optimal substructure and O(n log n) algorithm for Longest Increasing Subsequence",
        "correctness of Tarjan's strongly connected components algorithm via lowlink invariants",
        "max-flow min-cut theorem using residual graphs and augmenting paths",
        "lower bound Omega(n log n) for comparison-based sorting using decision trees",
        "amortized inverse-Ackermann bound for Union-Find with path compression and rank",
        "optimality of Huffman coding via greedy exchange argument",
        "correctness of Bellman-Ford negative cycle detection after V-1 relaxations",
        "competitive ratio of 2 for the online ski-rental break-even algorithm",
        "correctness of Morris in-order tree traversal in O(1) auxiliary space",
        "time-space trade-off for Count-Min Sketch epsilon-delta error guarantees",
        "Kruskal's MST proof using the cut property and cycle property",
        "expected O(n) runtime of randomized Quickselect via indicator random variables",
        "equivalence of bipartite matching and unit-capacity network flow",
    ]
    algo_templates = [
        "Write a formal proof of the {topic}. Explicitly state the loop invariant or "
        "induction hypothesis and analyze worst-case Big-O complexity.",
        "Prove and evaluate the {topic}. Include a counterexample where a key assumption is "
        "violated and compare alternative algorithms.",
        "Analyze the {topic} step-by-step, deriving tight upper and lower bounds.",
    ]
    for idx, topic in enumerate(algo_topics):
        group_id = f"algorithm_proof:{idx}"
        for tmpl in algo_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "algorithm_proof", group_id)
            )

    sec_topics = [
        "SSRF bypass via DNS rebinding, IPv6-mapped IPv4, and CGNAT 100.64.0.0/10 ranges",
        "JWT algorithm confusion (RS256 to HS256), kid path traversal, and jku spoofing",
        "blind second-order SQL injection in dynamically constructed ORDER BY and JSON paths",
        "OAuth 2.0 authorization code interception and CSRF when PKCE and state are omitted",
        "timing side-channel in HMAC verification and constant-time mitigation trade-offs",
        "container escape risks from privileged Docker sockets and writable /proc mounts",
        "cache-key confusion causing cross-tenant PII leakage in multi-tenant LLM proxies",
        "prompt injection exfiltrating system instructions and tool credentials via Markdown URLs",
        "stored XSS escaping SVG foreignObject sanitizers with Content-Security-Policy gaps",
        "IAM privilege escalation through PassRole combined with Lambda deployment permissions",
        "TLS downgrade and certificate pinning pitfalls behind corporate interception proxies",
        "race-condition coupon redemption TOCTOU bypass across distributed API workers",
        "insecure pickle/YAML deserialization enabling RCE through gadget chains",
        "password reset token predictability from weak PRNG entropy and missing rate limits",
        "supply-chain dependency confusion across private and public package registries",
        "webhook replay attacks due to missing timestamp tolerance and nonce deduplication",
    ]
    sec_templates = [
        "Perform a security threat model and audit for {topic}. Outline realistic exploit "
        "paths, blast radius, and defense-in-depth mitigations.",
        "Evaluate how an attacker could exploit {topic} without tripping naive regex filters. "
        "Specify strict controls and verification tests.",
        "Design a layered mitigation strategy against {topic} covering ingress validation, "
        "runtime isolation, logging, and automated regression checks.",
    ]
    for idx, topic in enumerate(sec_topics):
        group_id = f"security_audit:{idx}"
        for tmpl in sec_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "security_audit", group_id)
            )

    # ---- HARD / BOUNDARY FAST (label 0): ~72 ambiguous prompts ----
    hard_fast_items = [
        # Short coding syntax / stdlib lookups
        "How do I reverse a list in Python without modifying the original?",
        "What is the regex to match a YYYY-MM-DD date string?",
        "Write a one-line SQL SELECT to count orders grouped by status.",
        "How do I center a div vertically and horizontally with CSS flexbox?",
        "What Python method converts a JSON string into a dictionary?",
        "How do I check if a key exists in a JavaScript object?",
        "Give me the git command to undo the last commit but keep changes staged.",
        "How do I sort a list of dicts by the 'created_at' key in Python?",
        "What TypeScript type allows a string or null?",
        "How do I exit vim without saving changes?",
        "What is the bash command to find files larger than 100MB?",
        "How do I format a float to 2 decimal places in an f-string?",
        "How do I read an environment variable in Node.js?",
        "What is the Docker flag to map host port 8080 to container port 80?",
        "How do I deduplicate items in a Python list while keeping order?",
        "Show a quick curl command sending a JSON POST body with a Bearer token.",
        "What SQL keyword removes duplicate rows from a SELECT result?",
        "How do I make an async function return a resolved value in Python?",
        "What is the difference between `==` and `===` in JavaScript?",
        "How do I list all running systemd services on Linux?",
        "What pytest flag stops on the first failing test?",
        "How do I convert a Unix timestamp to an ISO string in JavaScript?",
        "What HTTP status code means a request exceeded the rate limit?",
        "How do I rename a local git branch?",
        # Short conceptual comparisons / explanations
        "Explain the difference between TCP and UDP in two sentences.",
        "Briefly compare REST and GraphQL for a mobile app.",
        "What is the difference between authentication and authorization?",
        "Explain what an index does in Postgres in plain English.",
        "Why do people use Redis instead of Postgres for rate limiting?",
        "In 3 bullets, compare synchronous and asynchronous I/O.",
        "What is idempotency in HTTP APIs? Give one simple example.",
        "Briefly explain what a JWT contains (header, payload, signature).",
        "What is the difference between a process and a thread?",
        "Explain horizontal vs vertical scaling in one short paragraph.",
        "What does CORS stand for and why do browsers enforce it?",
        "Compare `PUT` and `PATCH` in REST endpoints briefly.",
        "What is the difference between symmetric and asymmetric encryption?",
        "Explain what a CDN does for static assets in simple terms.",
        "What is a Python virtual environment and why use one?",
        "Compare SQL INNER JOIN and LEFT JOIN with a tiny example.",
        "What is the difference between latency and throughput?",
        "Explain what Docker Compose is in two sentences.",
        "What does ACID stand for in databases?",
        "Explain semantic caching vs exact caching in simple terms.",
        "What is the difference between 401 Unauthorized and 403 Forbidden?",
        "Briefly explain what Big-O O(n log n) means.",
        "What is a webhook compared to polling?",
        "Explain what rate limiting protects an API against.",
        # Multi-constraint summaries & formatting
        "Summarize this incident note in under 25 words without mentioning names: "
        "Alice restarted the worker after Redis OOM and latency dropped to normal.",
        "Extract only the HTTP method, path, and status code from: "
        "'POST /v1/chat/completions returned 429 after 120ms for tenant abc.'",
        "Rewrite this bug report politely, keeping the exact error code ECONNRESET "
        "and version 2.4.1 unchanged: 'fix ur broken api ECONNRESET on 2.4.1!'",
        "List the exact JSON keys from this snippet without changing values: "
        '{"model": "gpt-4o", "temperature": 0.2, "stream": true}',
        "Condense these requirements into 3 strict bullets: keep response under 150ms, "
        "never log API keys, and enforce a 2MB request body limit.",
        "Turn this slack message into a crisp commit message under 60 chars: "
        "'Hey fixed the missing null check in user profile email parser'",
        "Translate this log summary to clear non-technical English: "
        "'Circuit breaker opened after 5 upstream 503 timeouts in a row.'",
        "Convert this cron expression to plain English: '0 9 * * 1-5'.",
        # Simple debugging / typo fixes
        "Why does `nums = [3, 1, 2]; nums = nums.sort()` set nums to None?",
        "Fix the missing syntax error in this JSON: {'name': 'Bifrost', 'ok': true}",
        "Why is my React component logging twice in development mode?",
        "What causes a Python ModuleNotFoundError after installing with pip?",
        "Why does `git push` reject my commit with 'non-fast-forward'?",
        "My fetch call returns a Promise object instead of JSON. What did I miss?",
        "Why does a Postgres query say 'column \"user\" does not exist' when unquoted?",
        "Fix this Python indentation/typo: `if x = 5: print('hi')`.",
        # Mildly ambiguous short paraphrases / trade-off style phrasing
        "Compare Python list vs tuple memory usage briefly.",
        "When should I pick SQLite over Postgres for a small side project?",
        "Explain the basic trade-off between caching TTL length and staleness.",
        "Give a quick checklist of 4 things to verify before deploying a FastAPI app.",
        "Explain what a reverse proxy like Nginx does for a backend service.",
        "How do I debug a 502 Bad Gateway between Nginx and Uvicorn?",
        "What is the simplest way to benchmark an HTTP endpoint's p95 latency?",
        "Briefly explain why storing SHA-256 hashes is safer than plaintext API keys.",
    ]
    for idx, item in enumerate(hard_fast_items):
        samples.append((_msg(item), 0, "hard_fast", f"hard_fast:{idx}"))

    # ---- HARD / BOUNDARY FRONTIER (label 1): ~72 concise / subtle prompts ----
    hard_frontier_items = [
        # Concise architecture & design without giant walls of text
        "How do we prevent double-charging during concurrent Stripe webhook retries?",
        "Should we store tenant configs as Postgres JSONB or normalized tables at 50M rows?",
        "Why does Raft require a majority quorum, and how do split votes resolve?",
        "What is the flaw in checking account balance before updating it in two queries?",
        "Design the cache key schema for a multi-tenant LLM proxy so PII never leaks.",
        "How would you roll out a zero-downtime Postgres NOT NULL column migration?",
        "When does consistent hashing fail under hot keys, and how do virtual nodes help?",
        "Compare pessimistic locking vs optimistic concurrency for inventory reservations.",
        "How would you handle backpressure between an SSE upstream and a slow mobile client?",
        "Explain the thundering herd problem on cache expiry and compare two fixes.",
        "Why can DNS pinning break TLS SNI and HTTP/2 requests to a custom upstream?",
        "How do you safely isolate untrusted user URLs against DNS rebinding SSRF?",
        "Compare sliding-window log vs token-bucket rate limiting for bursty LLM traffic.",
        "How would you migrate a live Redis cache cluster with zero dropped sessions?",
        "Why does a circuit breaker need a single half-open probe instead of full traffic?",
        "Design a minimal idempotency-key store that survives worker crashes mid-request.",
        "What causes write amplification in LSM trees compared to B-trees?",
        "How would you shard a time-series metrics table to avoid monotonically hot pages?",
        "Compare event sourcing vs CDC outbox for guaranteeing reliable Kafka publishing.",
        "Why might global Secondary Indexes in DynamoDB cause throttling under burst writes?",
        "How do you prevent stale leader writes after a network partition in distributed locks?",
        "Explain tail-latency amplification in fan-out RPCs and how hedged requests fix it.",
        "How should an API gateway decide between retrying immediately and failing fast?",
        "Compare HNSW and IVF-Flat indexes for 10M 384-d embeddings under tight RAM limits.",
        # Subtle probability / math / ML reasoning
        "You pick a box at random from 3 boxes (GG, GS, SS) and draw gold. "
        "What is the chance the other coin is gold?",
        "Why does MSE perform poorly for heavily imbalanced fraud classification?",
        "Compare L1 and L2 regularization geometrically when two features are collinear.",
        "How do you detect and fix probability miscalibration in a binary classifier?",
        "Why can scaling unit-norm embeddings with StandardScaler hurt linear models?",
        "Derive why the birthday paradox reaches 50% collision around sqrt(N) samples.",
        "Explain Simpson's paradox with a concrete A/B testing conversion example.",
        "Why does cosine similarity degrade when comparing truncated 512-token embeddings?",
        "When is stratified k-fold cross-validation still optimistic due to template leakage?",
        "How does the variance-bias trade-off change as logistic regression C shrinks?",
        "What makes cross-entropy loss convex for logistic regression but not for MLPs?",
        "Show why taking the mean of per-bucket p95 latencies gives the wrong global p95.",
        "How many samples do you need to detect a 1% conversion lift with 80% power?",
        "Explain why precision-recall AUC is preferred over ROC-AUC for rare anomalies.",
        "Derive the expected wait time until the first retry succeeds with exponential backoff.",
        "Why does dropping correlated features change SHAP attribution values?",
        # Subtle debugging, concurrency, security (no fenced code blocks)
        "Our async FastAPI server freezes for 2s during embedding calls. Diagnose why.",
        "A client disconnects mid-SSE stream and our breaker flips from half-open to closed. Why?",
        "Why does Python's regex backtracking stall on 50,000 nested '{' characters?",
        "How could an attacker bypass a regex SSRF blocklist using CGNAT or IPv6-mapped IPs?",
        "Why does validating a URL host in Python before httpx connects leave a TOCTOU gap?",
        "Two Postgres transactions lock rows in opposite order under load. How do we eliminate it?",
        "Our Node/Python proxy leaks tenant A's semantic cache hit to tenant B on short prompts.",
        "How do you verify a credit card redactor doesn't corrupt order IDs or timestamps?",
        "Why is CORS not a defense against CSRF or server-side API abuse?",
        "How can JWT algorithm confusion let an attacker forge tokens with a public key?",
        "A Docker container runs as root with a writable mounted socket. Trace the escape path.",
        "Why does prompt injection via retrieved docs threaten tool-calling LLM agents?",
        "Our p99 latency spikes every 5 minutes only after adding Redis MGET hydration. Explain.",
        "How can a weak cache key omitting response_format or max_tokens break JSON callers?",
        "Why does storing raw provider keys in localStorage raise XSS blast radius?",
        "How do you keep a FastAPI + fastembed + ONNX container strictly under 512MB RSS?",
        # Ambiguous / nuanced engineering trade-offs
        "Evaluate whether we should route tool-calling prompts to a fast model at all.",
        "Compare Brier score vs log-loss when calibrating a thresholded routing model.",
        "Explain the trade-off between aggressive prompt compression and instruction adherence.",
        "When does adding an L2 semantic cache hurt total latency instead of helping?",
        "Analyze the risk of fail-open vs fail-closed rate limiting during a Redis outage.",
        "Should daily budget caps block sandbox demo traffic or only rate-limit by RPM?",
        "Compare storing audit diffs inline in Postgres vs offloading blobs to object storage.",
        "How would you design regression tests for non-deterministic LLM gateway fallbacks?",
        "What invariants guarantee a streaming proxy never double-counts or drops usage logs?",
        "Explain why greedy shortest-path routing breaks when weights are dynamic and delayed.",
        "Compare soft-revocation vs hard-deletion for hashed virtual API keys in audit logs.",
        "How do you balance recall vs false positives in entropy-based secret redaction?",
        "Evaluate the trade-off between pre-loading ML models at Docker build vs cold start.",
        "Why is a single-worker uvicorn process often safer than 4 workers on 512MB RAM?",
        "Compare cursor pagination vs offset pagination for a high-write trace log table.",
        "How would you structure an SLO and burn-rate alert for an LLM routing gateway?",
    ]
    for idx, item in enumerate(hard_frontier_items):
        samples.append((_msg(item), 1, "hard_frontier", f"hard_frontier:{idx}"))

    messages_list = [s[0] for s in samples]
    labels = [s[1] for s in samples]
    categories = [s[2] for s in samples]
    groups = [s[3] for s in samples]
    return messages_list, labels, categories, groups


def _embed_messages(
    messages_list: list[list[dict[str, str]]],
    *,
    use_test_embedder: bool = False,
) -> np.ndarray:
    def _query_text(msgs: list[dict[str, str]]) -> str:
        return "\n".join(
            f"{m.get('role', 'user')}: {m.get('content', '')}"
            for m in msgs
            if m.get("role") != "system"
        ).strip()

    texts = [_query_text(m) for m in messages_list]
    if use_test_embedder:
        return np.vstack([_hash_embed(t) for t in texts]).astype(np.float32)

    from fastembed import TextEmbedding

    cache_dir = os.getenv("FASTEMBED_CACHE_PATH") or None
    threads = max(1, int(os.getenv("FASTEMBED_THREADS", "2")))
    model = TextEmbedding(model_name=MODEL_NAME, cache_dir=cache_dir, threads=threads)
    vecs = []
    for raw in model.embed(texts):
        arr = np.asarray(raw, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        vecs.append(arr / norm if norm > 0.0 else arr)
    return np.vstack(vecs).astype(np.float32)


def train_and_export(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    use_test_embedder: bool = False,
) -> dict[str, Any]:
    import onnxruntime as ort
    from skl2onnx import convert_sklearn
    from skl2onnx.common.data_types import FloatTensorType
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import (
        accuracy_score,
        brier_score_loss,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
    )
    from sklearn.model_selection import (
        GroupShuffleSplit,
        StratifiedGroupKFold,
        cross_val_score,
    )
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    messages_list, labels, categories, groups = build_dataset()
    y = np.asarray(labels, dtype=np.int64)
    groups_arr = np.asarray(groups)
    unique_groups = len(set(groups))
    print(
        f"Dataset size: {len(y)} across {unique_groups} groups "
        f"(fast={int((y == 0).sum())}, frontier={int((y == 1).sum())})"
    )

    print(
        f"Embedding prompts ({'test hash fallback' if use_test_embedder else MODEL_NAME})..."
    )
    embeddings = _embed_messages(messages_list, use_test_embedder=use_test_embedder)
    X = np.vstack(
        [
            build_feature_vector(emb, msgs)
            for emb, msgs in zip(embeddings, messages_list, strict=True)
        ]
    ).astype(np.float32)
    assert X.shape == (len(y), TOTAL_FEATURE_DIM), f"Unexpected shape: {X.shape}"

    gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
    train_idx, test_idx = next(gss.split(X, y, groups=groups_arr))
    assert set(groups_arr[train_idx]).isdisjoint(set(groups_arr[test_idx])), (
        "Group leakage detected between train and test splits!"
    )
    X_train, X_test = X[train_idx], X[test_idx]
    y_train, y_test = y[train_idx], y[test_idx]

    emb_cols = list(range(EMBEDDING_DIM))
    struct_cols = list(range(EMBEDDING_DIM, TOTAL_FEATURE_DIM))
    preprocessor = ColumnTransformer(
        [
            ("emb", "passthrough", emb_cols),
            ("struct", StandardScaler(), struct_cols),
        ],
        remainder="drop",
    )
    pipe = Pipeline(
        [
            ("prep", preprocessor),
            ("clf", LogisticRegression(C=0.25, max_iter=1000, random_state=SEED)),
        ]
    )

    cv = StratifiedGroupKFold(n_splits=5)
    cv_f1_scores = cross_val_score(
        pipe, X, y, cv=cv, groups=groups_arr, scoring="f1"
    )
    cv_f1_mean = round(float(np.mean(cv_f1_scores)), 4)
    cv_f1_std = round(float(np.std(cv_f1_scores)), 4)

    pipe.fit(X_train, y_train)

    y_prob = pipe.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= PROFILE_THRESHOLDS["balanced"]).astype(np.int64)
    brier = round(float(brier_score_loss(y_test, y_prob)), 4)

    # Simple rule-based baseline evaluated on the exact same grouped test split.
    norm_tok = X_test[:, EMBEDDING_DIM + 0]
    has_code = X_test[:, EMBEDDING_DIM + 1]
    reasoning_density = X_test[:, EMBEDDING_DIM + 4]
    baseline_pred = (
        (has_code >= 1.0) | (reasoning_density >= 0.35) | (norm_tok >= 0.06)
    ).astype(np.int64)
    baseline_metrics = {
        "name": "rule_based_structural",
        "rule": (
            "has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 "
            "or norm_token_count >= 0.06"
        ),
        "accuracy": round(float(accuracy_score(y_test, baseline_pred)), 4),
        "precision": round(
            float(precision_score(y_test, baseline_pred, zero_division=0)), 4
        ),
        "recall": round(
            float(recall_score(y_test, baseline_pred, zero_division=0)), 4
        ),
        "f1": round(float(f1_score(y_test, baseline_pred, zero_division=0)), 4),
    }

    q10, q25, q50, q75, q90 = np.quantile(y_prob, [0.1, 0.25, 0.5, 0.75, 0.9])
    metrics = {
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "precision": round(float(precision_score(y_test, y_pred)), 4),
        "recall": round(float(recall_score(y_test, y_pred)), 4),
        "f1": round(float(f1_score(y_test, y_pred)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
        "brier_score": brier,
        "cv_f1_mean": cv_f1_mean,
        "cv_f1_std": cv_f1_std,
    }
    print(
        f"5-fold StratifiedGroupKFold CV F1: {cv_f1_mean:.4f} +/- {cv_f1_std:.4f}\n"
        f"Held-out grouped test ({len(y_test)} samples, "
        f"fast={int((y_test == 0).sum())}, frontier={int((y_test == 1).sum())}): "
        f"acc={metrics['accuracy']:.4f} prec={metrics['precision']:.4f} "
        f"rec={metrics['recall']:.4f} f1={metrics['f1']:.4f} "
        f"roc_auc={metrics['roc_auc']:.4f} brier={brier:.4f}\n"
        f"Rule-based baseline (same split): "
        f"acc={baseline_metrics['accuracy']:.4f} prec={baseline_metrics['precision']:.4f} "
        f"rec={baseline_metrics['recall']:.4f} f1={baseline_metrics['f1']:.4f}\n"
        f"Prob quantiles: min={float(y_prob.min()):.3f} p10={q10:.3f} p25={q25:.3f} "
        f"p50={q50:.3f} p75={q75:.3f} p90={q90:.3f} max={float(y_prob.max()):.3f}"
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = output_dir / "router.onnx"
    meta_path = output_dir / "router_meta.json"

    initial_types = [("features", FloatTensorType([None, TOTAL_FEATURE_DIM]))]
    clf = pipe.named_steps["clf"]
    onnx_model = convert_sklearn(
        pipe,
        initial_types=initial_types,
        options={id(clf): {"zipmap": False}},
        target_opset=17,
    )
    onnx_bytes = onnx_model.SerializeToString()
    if len(onnx_bytes) >= MAX_ONNX_BYTES:
        raise RuntimeError(f"ONNX model exceeds 5 MB limit: {len(onnx_bytes)} bytes")
    onnx_path.write_bytes(onnx_bytes)

    # Parity verification between scikit-learn and onnxruntime.
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = sess.get_inputs()[0].name
    ort_out = sess.run(None, {input_name: np.ascontiguousarray(X_test, dtype=np.float32)})
    ort_prob = np.asarray(ort_out[1], dtype=np.float32)[:, 1]
    max_diff = float(np.max(np.abs(ort_prob - y_prob)))
    print(f"Exported {onnx_path} ({len(onnx_bytes)} bytes), max ORT diff={max_diff:.2e}")
    if max_diff > 1e-4:
        raise RuntimeError(f"ONNX parity check failed: max_diff={max_diff}")

    category_counts: dict[str, int] = {}
    for cat in categories:
        category_counts[cat] = category_counts.get(cat, 0) + 1

    meta: dict[str, Any] = {
        "feature_version": FEATURE_VERSION,
        "embedding_model": "hash_fallback" if use_test_embedder else MODEL_NAME,
        "embedding_dim": EMBEDDING_DIM,
        "structural_features": list(STRUCTURAL_FEATURE_NAMES),
        "total_feature_dim": TOTAL_FEATURE_DIM,
        "class_labels": {"0": "fast", "1": "frontier"},
        "dataset": {
            "total": len(y),
            "train": len(y_train),
            "test": len(y_test),
            "test_fast": int((y_test == 0).sum()),
            "test_frontier": int((y_test == 1).sum()),
            "fast": int((y == 0).sum()),
            "frontier": int((y == 1).sum()),
            "unique_groups": unique_groups,
            "split_strategy": "GroupShuffleSplit(80/20) + StratifiedGroupKFold(5)",
            "categories": category_counts,
        },
        "metrics": metrics,
        "baseline_metrics": baseline_metrics,
        "probability_quantiles": {
            "min": round(float(y_prob.min()), 3),
            "p25": round(float(q25), 3),
            "p50": round(float(q50), 3),
            "p75": round(float(q75), 3),
            "max": round(float(y_prob.max()), 3),
        },
        "profile_thresholds": dict(PROFILE_THRESHOLDS),
        "escalation_margin": ESCALATION_MARGIN,
        "onnx_size_bytes": len(onnx_bytes),
        "ort_max_abs_diff": round(max_diff, 8),
        "seed": SEED,
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote metadata to {meta_path}")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Bifrost v2 ONNX complexity router.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for router.onnx and router_meta.json",
    )
    parser.add_argument(
        "--test-embedder",
        action="store_true",
        help="Use deterministic hash fallback instead of downloading bge-small (testing only).",
    )
    args = parser.parse_args()
    train_and_export(output_dir=args.output_dir, use_test_embedder=args.test_embedder)


if __name__ == "__main__":
    main()

```

### backend/pyproject.toml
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
ml = [
    "scikit-learn>=1.5.0",
    "skl2onnx>=1.17.0",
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

### backend/tests/test_cache_and_compression.py
```py
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db.models import ApiKey, DailyUsage, RequestLog, Tenant, generate_virtual_key
from app.db.session import create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.cache import MAX_L2_QUERY_CHARS, SemanticCache, _embedding_query_text
from app.pipeline.compressor import compress_messages
from app.pipeline.embedder import EmbeddingEngine


class _FakeRedis:
    """Minimal async in-memory Redis stub for L1/L2 cache + RPM eval tests."""

    def __init__(self, *, fail: bool = False) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.fail = fail

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("redis unreachable")

    async def get(self, key: str) -> str | None:
        self._check()
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        self._check()
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self._check()
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._check()
        zset = self.zsets.setdefault(key, {})
        added = sum(1 for member in mapping if member not in zset)
        zset.update(mapping)
        return added

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        self._check()
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1], reverse=True)
        members = [m for m, _ in items]
        return members[start:] if end == -1 else members[start : end + 1]

    async def zremrangebyrank(self, key: str, start: int, stop: int) -> int:
        self._check()
        zset = self.zsets.get(key)
        if not zset:
            return 0
        items = sorted(zset.items(), key=lambda kv: kv[1])
        n = len(items)
        lo = max(0, n + start if start < 0 else start)
        hi = min(n - 1, n + stop if stop < 0 else stop)
        if lo > hi:
            return 0
        removed = items[lo : hi + 1]
        for member, _ in removed:
            zset.pop(member, None)
        return len(removed)

    async def expire(self, key: str, _ttl: int) -> bool:
        self._check()
        return key in self.kv or key in self.zsets

    async def eval(self, *_args, **_kwargs) -> list[int]:
        self._check()
        return [1, 1, 0]


@pytest.fixture
async def cache_env(tmp_path: Path) -> AsyncIterator[tuple]:
    db_path = tmp_path / "cache.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory: async_sessionmaker = create_session_factory(engine)

    fake_redis = _FakeRedis()
    embedder = await EmbeddingEngine.create(use_test_fallback=True)
    cache = SemanticCache(redis_client=fake_redis, embedder=embedder)

    app = create_app(Settings(_env_file=None, ENV="test", SANDBOX_MODE=True))
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    app.state.redis = fake_redis
    app.state.embedder = embedder
    app.state.cache = cache
    app.state.sandbox_stream_delay_s = 0.0

    # Create two isolated tenants with virtual API keys.
    raw_a, prefix_a, hash_a = generate_virtual_key()
    raw_b, prefix_b, hash_b = generate_virtual_key()
    async with session_factory() as session:
        t_a = Tenant(name="Tenant A", daily_budget_usd=10.0)
        t_b = Tenant(name="Tenant B", daily_budget_usd=10.0)
        session.add_all([t_a, t_b])
        await session.flush()
        session.add_all(
            [
                ApiKey(tenant_id=t_a.id, key_prefix=prefix_a, key_hash=hash_a),
                ApiKey(tenant_id=t_b.id, key_prefix=prefix_b, key_hash=hash_b),
            ]
        )
        await session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, session_factory, fake_redis, cache, raw_a, raw_b

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


async def test_l1_exact_hit_json_and_sse_replay(cache_env: tuple) -> None:
    _, client, session_factory, _, _, key_a, _ = cache_env
    headers = {"Authorization": f"Bearer {key_a}"}
    payload = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Explain HTTP/2 multiplexing concisely."}],
    }

    r1 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r1.status_code == 200
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    # Identical JSON request -> L1 exact hit.
    r2 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r2.status_code == 200
    assert r2.headers["X-Bifrost-Cache"] == "L1_EXACT"
    assert int(r2.headers["X-Bifrost-Tokens-Saved"]) > 0
    assert float(r2.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0
    assert r2.json()["choices"][0]["message"]["content"] == (
        r1.json()["choices"][0]["message"]["content"]
    )

    # Identical request with stream=true -> L1 hit replayed as valid OpenAI SSE.
    stream_payload = {**payload, "stream": True, "stream_options": {"include_usage": True}}
    chunks: list[dict] = []
    saw_done = False
    async with client.stream(
        "POST", "/v1/chat/completions", headers=headers, json=stream_payload
    ) as r3:
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Cache"] == "L1_EXACT"
        assert "text/event-stream" in r3.headers["content-type"]
        async for line in r3.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                saw_done = True
                break
            chunks.append(json.loads(raw))

    assert saw_done is True
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    replayed = "".join(
        c["choices"][0]["delta"].get("content", "") for c in chunks if c.get("choices")
    )
    assert replayed == r1.json()["choices"][0]["message"]["content"]

    async with session_factory() as session:
        usage = (
            await session.execute(select(DailyUsage).where(DailyUsage.requests == 3))
        ).scalar_one()
        assert usage.cache_hits == 2

        log = await session.get(RequestLog, r2.headers["X-Bifrost-Trace-Id"])
        assert log is not None
        assert log.cache_status == "L1_EXACT"
        assert log.similarity_score == 1.0
        timings = json.loads(log.stage_timings_json)
        assert {"guard_ms", "redact_ms", "cache_ms", "compress_ms", "upstream_ms"}.issubset(
            timings.keys()
        )


async def test_l2_semantic_hit_on_paraphrased_prompt(cache_env: tuple) -> None:
    _, client, session_factory, _, _, key_a, _ = cache_env
    headers = {"Authorization": f"Bearer {key_a}"}

    first = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "sandbox-frontier",
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Explain how PostgreSQL MVCC vacuum prevents transaction wraparound "
                        "in production databases"
                    ),
                }
            ],
        },
    )
    assert first.status_code == 200
    assert first.headers["X-Bifrost-Cache"] == "MISS"

    # Paraphrased prompt (different canonical hash -> misses L1, hits L2 cosine index).
    second = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "sandbox-frontier",
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Can you please tell me how PostgreSQL MVCC vacuum prevents "
                        "transaction wraparound for production databases?"
                    ),
                }
            ],
        },
    )
    assert second.status_code == 200
    assert second.headers["X-Bifrost-Cache"] == "L2_SEMANTIC"
    assert float(second.headers["X-Bifrost-Similarity"]) >= 0.92
    assert int(second.headers["X-Bifrost-Tokens-Saved"]) > 0
    assert second.json()["choices"][0]["message"]["content"] == (
        first.json()["choices"][0]["message"]["content"]
    )

    async with session_factory() as session:
        log = await session.get(RequestLog, second.headers["X-Bifrost-Trace-Id"])
        assert log is not None
        assert log.cache_status == "L2_SEMANTIC"
        assert log.similarity_score is not None and log.similarity_score >= 0.92


async def test_strict_tenant_and_system_prompt_isolation(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, key_b = cache_env
    prompt = {"role": "user", "content": "What are the benefits of Redis pipelining?"}

    r_a = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={"model": "sandbox-frontier", "messages": [prompt]},
    )
    assert r_a.headers["X-Bifrost-Cache"] == "MISS"

    # Tenant B sending the exact same prompt must NOT hit Tenant A's cache.
    r_b = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_b}"},
        json={"model": "sandbox-frontier", "messages": [prompt]},
    )
    assert r_b.headers["X-Bifrost-Cache"] == "MISS"

    # Same tenant with a different system prompt must NOT hit cache.
    r_sys = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={
            "model": "sandbox-frontier",
            "messages": [{"role": "system", "content": "Reply in haiku."}, prompt],
        },
    )
    assert r_sys.headers["X-Bifrost-Cache"] == "MISS"


async def test_cache_bypass_conditions(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    headers = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Define idempotency in REST APIs."}],
    }
    # Populate cache first.
    warm = await client.post("/v1/chat/completions", headers=headers, json=base)
    assert warm.headers["X-Bifrost-Cache"] == "MISS"

    r_temp = await client.post(
        "/v1/chat/completions", headers=headers, json={**base, "temperature": 0.8}
    )
    assert r_temp.headers["X-Bifrost-Cache"] == "BYPASS"

    r_tools = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            **base,
            "tools": [{"type": "function", "function": {"name": "get_weather"}}],
        },
    )
    assert r_tools.headers["X-Bifrost-Cache"] == "BYPASS"

    r_funcs = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={**base, "functions": [{"name": "get_weather"}]},
    )
    assert r_funcs.headers["X-Bifrost-Cache"] == "BYPASS"

    r_fc = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={**base, "function_call": {"name": "get_weather"}},
    )
    assert r_fc.headers["X-Bifrost-Cache"] == "BYPASS"

    r_n = await client.post(
        "/v1/chat/completions", headers=headers, json={**base, "n": 2}
    )
    assert r_n.headers["X-Bifrost-Cache"] == "BYPASS"

    r_hdr = await client.post(
        "/v1/chat/completions",
        headers={**headers, "X-Bifrost-Cache-Bypass": "true"},
        json=base,
    )
    assert r_hdr.headers["X-Bifrost-Cache"] == "BYPASS"


async def test_cache_fails_open_when_redis_down(cache_env: tuple) -> None:
    app, client, _, fake_redis, _, key_a, _ = cache_env
    fake_redis.fail = True
    app.state.cache.set_clients(redis_client=AsyncMock(get=AsyncMock(side_effect=ConnectionError)))
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert resp.status_code == 200
    assert resp.headers["X-Bifrost-Cache"] == "MISS"


def test_compressor_saves_tokens_on_verbose_prompt() -> None:
    verbose = (
        "Hello there, I hope you are doing well!   \n\n\n"
        "Could you please basically, honestly, really help me in order to understand "
        "why our distributed queue is experiencing very high tail latency at this point in time? "
        "Please note that, as a matter of fact, due to the fact that we are actually seeing "
        "really long GC pauses on worker-07, kind of sort of every 15 minutes, it is pretty much "
        "causing timeouts in the event that more than 500 messages arrive concurrently. "
        "Honestly, we would really appreciate a very clear explanation for the purpose of "
        "diagnosing whether the root cause is memory pressure or lock contention, you know, "
        "to be honest I mean it is somewhat urgent and we literally need actionable next steps. "
        "Thank you in advance for your help! Please let me know if you need anything else."
    )
    res = compress_messages([{"role": "user", "content": verbose}], profile="balanced")
    assert res.tokens_saved > 0
    assert res.tokens_in_sent < res.tokens_in_orig
    assert "worker-07" in res.messages[0]["content"]
    assert "500" in res.messages[0]["content"]
    assert "15" in res.messages[0]["content"]
    assert res.diff_payload["tokens_orig"] == res.tokens_in_orig
    assert res.diff_payload["tokens_sent"] == res.tokens_in_sent
    assert 0 < res.diff_payload["ratio"] < 1.0


def test_compressor_preserves_code_json_urls_and_system_prompt() -> None:
    code_block = (
        "```python\n"
        "def   weird_spacing(x,  y):\n"
        "    # hello there, please note that in order to keep this exact!\n"
        "    return   {'k':  x +   y}\n"
        "```"
    )
    json_payload = '{"url":  "https://example.com/a?b=1",  "note": "in order to keep   spaces"}'
    url = "https://docs.example.com/api/v2/items?filter=hello%20there&limit=10"
    sys_msg = "Hello there,   please note that in order to answer accurately, stay concise."

    user_msg = (
        f"Hi there, I hope you are doing well!   In order to debug this issue:\n\n\n"
        f"{code_block}\n\n"
        f"Payload: {json_payload}\n"
        f"Docs: {url}\n"
        f"Thank you in advance for your help!"
    )

    res = compress_messages(
        [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ],
        profile="balanced",
    )
    # System prompt untouched in balanced mode.
    assert res.messages[0]["content"] == sys_msg
    compressed_user = res.messages[1]["content"]
    # Fenced code block, JSON payload, and URL MUST remain 100% byte-identical.
    assert code_block in compressed_user
    assert json_payload in compressed_user
    assert url in compressed_user
    assert res.tokens_saved > 0


async def test_aborted_stream_not_stored_in_cache(cache_env: tuple) -> None:
    app, client, _, _, _, key_a, _ = cache_env

    class _PartialStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield (
                b'data: {"id":"c1","model":"gpt-4o","choices":'
                b'[{"index":0,"delta":{"content":"Partial"},"finish_reason":null}]}\n\n'
            )

    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_PartialStream(),
            )
        )
    )
    payload = {"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "Hi"}]}
    hdrs = {"Authorization": f"Bearer {key_a}", "X-Provider-Key": "provider-key"}

    async with client.stream("POST", "/v1/chat/completions", headers=hdrs, json=payload) as r1:
        assert r1.status_code == 200
        await r1.aread()

    async with client.stream("POST", "/v1/chat/completions", headers=hdrs, json=payload) as r2:
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "MISS"
        await r2.aread()


async def test_long_prompt_skips_l2_keeps_l1(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    filler = "PostgreSQL vacuum MVCC wraparound analysis " * 45
    assert len(filler) > MAX_L2_QUERY_CHARS

    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": filler}]},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_exact = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": filler}]},
    )
    assert r_exact.headers["X-Bifrost-Cache"] == "L1_EXACT"

    r_para = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            "model": "sandbox-frontier",
            "messages": [{"role": "user", "content": f"Please explain: {filler}"}],
        },
    )
    assert r_para.headers["X-Bifrost-Cache"] == "MISS"


async def test_cache_scope_separates_response_format_and_max_tokens(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Return status ok."}],
    }
    r1 = await client.post("/v1/chat/completions", headers=hdrs, json={**base, "max_tokens": 50})
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_tok = await client.post(
        "/v1/chat/completions", headers=hdrs, json={**base, "max_tokens": 200}
    )
    assert r_tok.headers["X-Bifrost-Cache"] == "MISS"

    r_fmt = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "max_tokens": 50, "response_format": {"type": "json_object"}},
    )
    assert r_fmt.headers["X-Bifrost-Cache"] == "MISS"


def test_compressor_perf_hello_world_and_inline_code() -> None:
    start = time.perf_counter()
    compress_messages([{"role": "user", "content": "{" * 50000}], profile="balanced")
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 50.0

    res = compress_messages(
        [{"role": "user", "content": "Hello world, inspect `in order to  keep` please."}],
        profile="balanced",
    )
    assert "Hello world" in res.messages[0]["content"]
    assert "`in order to  keep`" in res.messages[0]["content"]


async def test_custom_upstream_and_anon_byok_never_cached_or_leaked(cache_env: tuple) -> None:
    app, client, session_factory, _, _, key_a, key_b = cache_env
    calls = 0

    def _custom_upstream(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "id": f"chatcmpl-custom-{calls}",
                "object": "chat.completion",
                "created": 1735689600,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": f"Secret reply #{calls}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_custom_upstream))
    fake_addrinfo = [(2, 1, 6, "", ("93.184.216.34", 443))]
    payload = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "Sensitive prompt from user one"}],
    }

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        r1 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_a}",
                "X-Provider-Key": "provider-key-a",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        r2 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_a}",
                "X-Provider-Key": "provider-key-a",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        # Another user on the same custom upstream must never see r1's reply.
        r3 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_b}",
                "X-Provider-Key": "provider-key-b",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        # Anonymous live BYOK must not cache or persist prompt previews into sandbox logs.
        anon = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "anon-provider-key"},
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "PRIVATE_ANON_BYOK_PROMPT"}],
            },
        )

    assert r1.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r2.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r3.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r1.json()["choices"][0]["message"]["content"] == "Secret reply #1"
    assert r2.json()["choices"][0]["message"]["content"] == "Secret reply #2"
    assert r3.json()["choices"][0]["message"]["content"] == "Secret reply #3"

    assert anon.headers["X-Bifrost-Cache"] == "BYPASS"
    anon_trace = anon.headers["X-Bifrost-Trace-Id"]
    async with session_factory() as session:
        log = await session.get(RequestLog, anon_trace)
        assert log is not None
        assert "PRIVATE_ANON_BYOK_PROMPT" not in (log.diff_payload_json or "")


async def test_cache_scope_separates_sandbox_and_live_modes(cache_env: tuple) -> None:
    _, _, _, _, cache, _, _ = cache_env
    messages = [{"role": "user", "content": "Explain consistent hashing."}]
    completion = {
        "id": "chatcmpl-sbx",
        "object": "chat.completion",
        "model": "gpt-4o",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Sandbox mock"},
                "finish_reason": "stop",
            }
        ],
    }
    await cache.store(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        completion=completion,
        model_served="gpt-4o",
        tokens_out=2,
        mode="sandbox",
    )
    sbx_hit = await cache.lookup(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        mode="sandbox",
    )
    live_miss = await cache.lookup(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        mode="live",
    )
    assert sbx_hit.status == "L1_EXACT"
    assert live_miss.status == "MISS"


def test_compressor_preserves_tool_history_and_python_indentation() -> None:
    # Build > ACTIVE_WINDOW_TURNS messages containing repeated turns + tool_calls + tool reply.
    repeated_user = {"role": "user", "content": "Check status"}
    tool_call_msg = {
        "role": "assistant",
        "content": "Calling tool now.   In order to check status:",
        "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "status", "arguments": "{}"}}
        ],
    }
    tool_reply = {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "In order to report:   ok   please note that ready",
    }
    messages = [
        repeated_user,
        tool_call_msg,
        tool_reply,
        {"role": "assistant", "content": "Turn 1"},
        {"role": "user", "content": "Turn 2"},
        {"role": "assistant", "content": "Turn 3"},
        {"role": "user", "content": "Turn 4"},
        {"role": "assistant", "content": "Turn 5"},
        repeated_user,
        {"role": "assistant", "content": "Final turn"},
    ]
    res = compress_messages(messages, profile="aggressive")
    assert len(res.messages) == len(messages)
    assert res.messages[1] == tool_call_msg
    assert res.messages[2] == tool_reply

    indented = (
        "Hello there, in order to fix this function:\n"
        "def add(a, b):\n"
        "    if a > 0:\n"
        "        return a  +  b\n"
        "    return b"
    )
    res_indent = compress_messages([{"role": "user", "content": indented}], profile="balanced")
    out = res_indent.messages[0]["content"]
    assert "\n    if a > 0:\n" in out
    assert "\n        return a + b\n" in out
    assert "\n    return b" in out


async def test_l2_eviction_during_embed_does_not_raise_key_error(cache_env: tuple) -> None:
    _, _, _, _, cache, _, _ = cache_env
    messages = [{"role": "user", "content": "Explain raft leader election"}]
    completion = {
        "id": "chatcmpl-evict",
        "object": "chat.completion",
        "model": "gpt-4o",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Raft reply"},
                "finish_reason": "stop",
            }
        ],
    }
    await cache.store(
        tenant_id="tenant-evict",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        completion=completion,
        model_served="gpt-4o",
        tokens_out=2,
    )
    orig_embed = cache._embedder.embed

    async def _evicting_embed(text: str):
        vec = await orig_embed(text)
        # Simulate concurrent LRU eviction of both per-tenant ring and global LRU.
        cache._l2.pop("tenant-evict", None)
        cache._global_lru.clear()
        return vec

    cache._embedder.embed = _evicting_embed
    try:
        res = await cache.lookup(
            tenant_id="tenant-evict",
            model_requested="gpt-4o",
            profile="balanced",
            messages=[{"role": "user", "content": "Explain raft leader election!"}],
        )
    finally:
        cache._embedder.embed = orig_embed
    assert res.status in {"L2_SEMANTIC", "MISS"}


async def test_multimodal_images_skip_l2_semantic_cache(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    img1 = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is shown in this image?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}},
            ],
        }
    ]
    img2 = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is shown in this image?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/dog.png"}},
            ],
        }
    ]
    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img1},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    # Different image with identical text caption must NOT hit L2 semantic cache.
    r2 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img2},
    )
    assert r2.headers["X-Bifrost-Cache"] == "MISS"

    # Exact same image + caption still hits L1 exact cache.
    r3 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img1},
    )
    assert r3.headers["X-Bifrost-Cache"] == "L1_EXACT"


async def test_cache_scope_separates_sampling_params(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "List three prime numbers."}],
    }
    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_top_p = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.5, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r_top_p.headers["X-Bifrost-Cache"] == "MISS"

    r_mct = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 128, "temperature": 0.1},
    )
    assert r_mct.headers["X-Bifrost-Cache"] == "MISS"

    r_temp = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.2},
    )
    assert r_temp.headers["X-Bifrost-Cache"] == "MISS"

    r_pen = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            **base,
            "top_p": 0.9,
            "max_completion_tokens": 64,
            "temperature": 0.1,
            "presence_penalty": 0.5,
        },
    )
    assert r_pen.headers["X-Bifrost-Cache"] == "MISS"

    r_same = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r_same.headers["X-Bifrost-Cache"] == "L1_EXACT"


def test_embedding_query_text_keeps_recent_turns() -> None:
    old_history = [
        {"role": "user", "content": "OLD_TURN " * 250},
        {"role": "assistant", "content": "OLD_REPLY " * 100},
        {"role": "user", "content": "LATEST_QUESTION_MARKER"},
    ]
    q = _embedding_query_text(old_history)
    assert len(q) <= MAX_L2_QUERY_CHARS
    assert "LATEST_QUESTION_MARKER" in q
    assert "OLD_TURN" not in q

```

### backend/tests/test_control_plane.py
```py
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport

from app.config import Settings
from app.db.models import ApiKey, RequestLog, Tenant, generate_virtual_key
from app.main import create_app
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.router import decide_route


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        bucket = self.zsets.setdefault(key, {})
        bucket.update(mapping)
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        return 0

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        bucket = self.zsets.get(key, {})
        ordered = sorted(bucket.items(), key=lambda kv: kv[1], reverse=True)
        return [k for k, _ in ordered[start : end + 1]]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


class _StubRouter:
    def __init__(self, score: float = 0.1) -> None:
        self.score = score
        self.is_loaded = True

    def needs_embedding(
        self,
        *,
        model_requested: str,
        tools: Any = None,
        route_mode: str | None = None,
    ) -> bool:
        return not tools and (route_mode or "").lower() != "pinned"

    async def route(
        self,
        embedding_vec: Any,
        messages: Any,
        *,
        model_requested: str,
        profile: str | None = "balanced",
        tools: Any = None,
        route_mode: str | None = None,
        token_count: int | None = None,
    ) -> Any:
        return decide_route(
            model_requested=model_requested,
            profile=profile,
            complexity_score=self.score,
            tools=tools,
            route_mode=route_mode,
        )


@pytest.fixture
async def cp_app(tmp_path: Path) -> AsyncIterator[Any]:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'cp_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=True,
        ADMIN_API_KEY="adm_secret_test_key",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        fake_redis = _FakeRedis()
        app.state.redis = fake_redis
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(redis_client=fake_redis, embedder=app.state.embedder)
        app.state.router = _StubRouter(score=0.1)
        app.state.sandbox_stream_delay_s = 0.0
        yield app


@pytest.mark.asyncio
async def test_overview_timeseries_and_trace_inspector(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Cache miss + fast route + verbose prompt for compression.
        verbose = (
            "Hello there, please can you kindly basically actually help explain simply "
            "what photosynthesis is in plants and why chlorophyll appears green?"
        )
        r1 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": verbose}]},
            headers={"X-Bifrost-Profile": "balanced"},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"

        # 2) Exact L1 cache hit.
        r2 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": verbose}]},
            headers={"X-Bifrost-Profile": "balanced"},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "L1_EXACT"

        # 3) Complex frontier route (high complexity score).
        cp_app.state.router.score = 0.92
        r3 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "Prove Dijkstra correctness."}],
            },
            headers={"X-Bifrost-Profile": "quality", "X-Bifrost-Cache-Bypass": "true"},
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Model-Served"] == "gpt-4o"

        overview = (await client.get("/api/metrics/overview?days=7")).json()
        assert overview["total_requests"] == 3
        assert overview["cache_hits_l1"] == 1
        assert overview["cache_hits_l2"] == 0
        assert overview["cache_hit_rate"] == pytest.approx(1 / 3, abs=1e-3)
        assert overview["tokens_saved"] > 0
        assert overview["cost_saved_usd"] > 0.0
        assert overview["routing_breakdown"]["fast"] == 1
        assert overview["routing_breakdown"]["frontier"] == 1
        assert overview["routing_breakdown"]["cached"] == 1

        ts = (await client.get("/api/metrics/timeseries?days=14")).json()
        assert len(ts["series"]) == 14
        assert sum(pt["requests"] for pt in ts["series"]) == 3
        assert sum(pt["cache_hits"] for pt in ts["series"]) == 1

        # Pagination + filters.
        page = (await client.get("/api/requests?limit=2&offset=0")).json()
        assert page["total"] == 3
        assert len(page["items"]) == 2
        assert isinstance(page["items"][0]["stage_timings"], dict)
        # H1: anonymous sandbox reads omit diff_payload prompt previews.
        assert page["items"][0]["diff_payload"] == {}

        filtered = (await client.get("/api/requests?cache_status=L1_EXACT")).json()
        assert filtered["total"] == 1
        assert filtered["items"][0]["trace_id"] == r2.headers["X-Bifrost-Trace-Id"]

        detail = await client.get(f"/api/requests/{r1.headers['X-Bifrost-Trace-Id']}")
        assert detail.status_code == 200
        assert detail.json()["model_served"] == "gpt-4o-mini"
        assert detail.json()["diff_payload"] == {}

        # Admin caller still sees diff_payload prompt previews on sandbox traces.
        adm_detail = await client.get(
            f"/api/requests/{r1.headers['X-Bifrost-Trace-Id']}",
            headers={"Authorization": "Bearer adm_secret_test_key"},
        )
        assert adm_detail.status_code == 200
        assert "original_preview" in adm_detail.json()["diff_payload"]


@pytest.mark.asyncio
async def test_tenant_isolation_and_admin_header(cp_app: Any) -> None:
    raw_b, prefix_b, hash_b = generate_virtual_key()
    async with cp_app.state.session_factory() as session:
        session.add(Tenant(id="tenant-b", name="Tenant B"))
        await session.flush()
        session.add(
            ApiKey(
                tenant_id="tenant-b",
                key_prefix=prefix_b,
                key_hash=hash_b,
                rpm_limit=60,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Sandbox creates a trace.
        r_a = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Hi A"}]},
        )
        trace_a = r_a.headers["X-Bifrost-Trace-Id"]

        # Tenant B cannot read Tenant A/sandbox trace.
        denied = await client.get(
            f"/api/requests/{trace_a}",
            headers={"Authorization": f"Bearer {raw_b}"},
        )
        assert denied.status_code == 404

        # Admin key with X-Tenant-Id can inspect both scopes cleanly.
        adm_b = await client.get(
            f"/api/requests/{trace_a}",
            headers={
                "Authorization": "Bearer adm_secret_test_key",
                "X-Tenant-Id": "tenant-b",
            },
        )
        assert adm_b.status_code == 404

        adm_sb = await client.get(
            f"/api/requests/{trace_a}",
            headers={
                "Authorization": "Bearer adm_secret_test_key",
                "X-Tenant-Id": "sandbox",
            },
        )
        assert adm_sb.status_code == 200


@pytest.mark.asyncio
async def test_virtual_key_lifecycle_and_system_status(cp_app: Any) -> None:
    admin_hdr = {"Authorization": "Bearer adm_secret_test_key"}
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # H1: anonymous sandbox callers cannot mint or revoke keys.
        anon_create = await client.post(
            "/api/keys", json={"rpm_limit": 30, "daily_budget_usd": 2.0}
        )
        assert anon_create.status_code == 403
        anon_del = await client.delete("/api/keys/some-key-id")
        assert anon_del.status_code == 403

        bad = await client.post(
            "/api/keys",
            json={"rpm_limit": 0, "daily_budget_usd": 5.0},
            headers=admin_hdr,
        )
        assert bad.status_code == 422

        created = await client.post(
            "/api/keys",
            json={"rpm_limit": 120, "daily_budget_usd": 25.0},
            headers=admin_hdr,
        )
        assert created.status_code == 201
        body = created.json()
        raw_key = body["api_key"]
        key_id = body["id"]
        assert raw_key.startswith("bf_live_")
        assert "key_hash" not in body

        # Key authenticates proxy call.
        proxy_ok = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Key check"}]},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert proxy_ok.status_code == 200

        # List never leaks raw key or key_hash.
        listed = (await client.get("/api/keys")).json()
        assert len(listed) == 1
        assert "api_key" not in listed[0]
        assert "key_hash" not in listed[0]
        assert listed[0]["id"] == key_id
        assert listed[0]["revoked_at"] is None

        # Revoke key (admin) -> subsequent proxy call fails with 401.
        revoked = await client.delete(f"/api/keys/{key_id}", headers=admin_hdr)
        assert revoked.status_code == 200
        assert revoked.json()["revoked_at"] is not None

        proxy_denied = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "After revoke"}]},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert proxy_denied.status_code == 401

        # Trigger a circuit breaker failure so snapshot contains real provider data.
        breaker = cp_app.state.circuit_breakers.get("openai")
        await breaker.record_failure()

        status = (await client.get("/api/system/status")).json()
        assert status["sandbox_mode"] is True
        assert status["embedder_mode"] == "test_fallback"
        assert status["router_ready"] is True
        assert "cache_entries_in_memory" in status
        assert status["circuit_breakers"]["openai"]["state"] == "closed"
        assert status["circuit_breakers"]["openai"]["consecutive_failures"] == 1
        assert status["circuit_breakers"]["openai"]["seconds_until_retry"] == 0


@pytest.mark.asyncio
async def test_key_limit_escalation_blocked_for_non_admin(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws = (await client.post("/api/workspaces", json={"name": "Capped WS"})).json()
        ws_hdr = {"Authorization": f"Bearer {ws['api_key']}"}

        # Exceeding caller RPM (60) or tenant daily budget (5.0) must be rejected with 403.
        over_rpm = await client.post(
            "/api/keys",
            json={"rpm_limit": 200, "daily_budget_usd": 5.0},
            headers=ws_hdr,
        )
        assert over_rpm.status_code == 403

        over_budget = await client.post(
            "/api/keys",
            json={"rpm_limit": 60, "daily_budget_usd": 50.0},
            headers=ws_hdr,
        )
        assert over_budget.status_code == 403

        within = await client.post(
            "/api/keys",
            json={"rpm_limit": 30, "daily_budget_usd": 2.5},
            headers=ws_hdr,
        )
        assert within.status_code == 201


@pytest.mark.asyncio
async def test_sandbox_false_requires_auth(tmp_path: Path) -> None:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="prod",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'prod_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=False,
        ADMIN_API_KEY="adm_prod_secret",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        app.state.redis = _FakeRedis()
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(
            redis_client=app.state.redis, embedder=app.state.embedder
        )
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for path in (
                "/api/metrics/overview",
                "/api/metrics/timeseries",
                "/api/requests",
                "/api/keys",
                "/api/system/status",
            ):
                resp = await client.get(path)
                assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"

            # Admin key succeeds.
            ok = await client.get(
                "/api/system/status",
                headers={"Authorization": "Bearer adm_prod_secret"},
            )
            assert ok.status_code == 200


@pytest.mark.asyncio
async def test_workspace_creation_isolation_and_redacted_logs(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws_a = await client.post("/api/workspaces", json={"name": "  Alpha Team  "})
        assert ws_a.status_code == 201
        a = ws_a.json()
        assert a["name"] == "Alpha Team"
        assert a["tenant_id"].startswith("ws_")
        assert a["api_key"].startswith("bf_live_")
        assert a["api_key"].startswith(a["key_prefix"])

        ws_b = await client.post("/api/workspaces", json={"name": "Beta Team"})
        assert ws_b.status_code == 201
        b = ws_b.json()
        assert b["tenant_id"] != a["tenant_id"]

        bad_ws = await client.post("/api/workspaces", json={"name": "   "})
        assert bad_ws.status_code == 422

        hdr_a = {"Authorization": f"Bearer {a['api_key']}"}
        hdr_b = {"Authorization": f"Bearer {b['api_key']}"}

        # Workspace A sends a prompt containing PII and a secret.
        secret_email = "private-alice@example.com"
        secret_key = "sk-proj-999988887777666655554444"
        r_a = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": [
                    {
                        "role": "user",
                        "content": f"Contact {secret_email} with key {secret_key} please.",
                    }
                ],
            },
            headers=hdr_a,
        )
        assert r_a.status_code == 200
        trace_a = r_a.headers["X-Bifrost-Trace-Id"]

        # Workspace A sees its own data.
        assert (await client.get("/api/metrics/overview", headers=hdr_a)).json()[
            "total_requests"
        ] == 1
        assert (await client.get(f"/api/requests/{trace_a}", headers=hdr_a)).status_code == 200
        keys_a = (await client.get("/api/keys", headers=hdr_a)).json()
        assert len(keys_a) == 1
        assert "api_key" not in keys_a[0]
        assert "key_hash" not in keys_a[0]

        # Sandbox and Workspace B are 100% isolated from Workspace A.
        assert (await client.get("/api/metrics/overview")).json()["total_requests"] == 0
        assert (await client.get(f"/api/requests/{trace_a}")).status_code == 404
        assert (await client.get("/api/metrics/overview", headers=hdr_b)).json()[
            "total_requests"
        ] == 0
        assert (await client.get("/api/requests", headers=hdr_b)).json()["total"] == 0
        assert (await client.get(f"/api/requests/{trace_a}", headers=hdr_b)).status_code == 404
        assert (
            await client.delete(f"/api/keys/{keys_a[0]['id']}", headers=hdr_b)
        ).status_code == 404

        # Admin key can still audit Workspace A.
        adm_a = await client.get(
            f"/api/requests/{trace_a}",
            headers={"Authorization": "Bearer adm_secret_test_key", "X-Tenant-Id": a["tenant_id"]},
        )
        assert adm_a.status_code == 200

        # RequestLog diff payload contains ONLY redacted text, never raw PII or secrets.
        async with cp_app.state.session_factory() as session:
            log = await session.get(RequestLog, trace_a)
            assert log is not None
            raw_json = log.diff_payload_json or ""
            assert secret_email not in raw_json
            assert secret_key not in raw_json


@pytest.mark.asyncio
async def test_workspace_creation_ip_rate_limited(cp_app: Any) -> None:
    calls = 0

    async def _rate_limited_eval(*args: Any, **kwargs: Any) -> list[int]:
        nonlocal calls
        calls += 1
        if calls > 5:
            return [0, 5, 42]
        return [1, calls, 0]

    cp_app.state.redis.eval = _rate_limited_eval

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for i in range(5):
            r = await client.post("/api/workspaces", json={"name": f"WS {i}"})
            assert r.status_code == 201
        blocked = await client.post("/api/workspaces", json={"name": "WS 6"})
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "42"


@pytest.mark.asyncio
async def test_workspace_creation_uses_cf_connecting_ip(cp_app: Any) -> None:
    seen_keys: list[str] = []

    async def _capture_eval(_script: str, _numkeys: int, key: str, *args: Any) -> list[int]:
        seen_keys.append(key)
        return [1, 1, 0]

    cp_app.state.redis.eval = _capture_eval
    spoofed_headers = {
        "CF-Connecting-IP": "203.0.113.10",
        "True-Client-IP": "198.51.100.20",
        "X-Forwarded-For": "192.0.2.30, 10.0.0.1",
    }

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Default TRUST_CF_HEADERS=False ignores CF-Connecting-IP / True-Client-IP.
        assert cp_app.state.settings.TRUST_CF_HEADERS is False
        r_untrusted = await client.post(
            "/api/workspaces",
            json={"name": "Untrusted CF Workspace"},
            headers=spoofed_headers,
        )
        assert r_untrusted.status_code == 201

        cp_app.state.settings.TRUST_CF_HEADERS = True
        r_trusted = await client.post(
            "/api/workspaces",
            json={"name": "CF IP Workspace"},
            headers=spoofed_headers,
        )
        assert r_trusted.status_code == 201
    assert len(seen_keys) == 2
    assert "10.0.0.1" in seen_keys[0]
    assert "203.0.113.10" not in seen_keys[0]
    assert "203.0.113.10" in seen_keys[1]
    assert "198.51.100.20" not in seen_keys[1]
    assert "192.0.2.30" not in seen_keys[1]


@pytest.mark.asyncio
async def test_workspace_creation_uses_rightmost_xff_hop(cp_app: Any) -> None:
    seen_keys: list[str] = []

    async def _capture_eval(_script: str, _numkeys: int, key: str, *args: Any) -> list[int]:
        seen_keys.append(key)
        return [1, 1, 0]

    cp_app.state.redis.eval = _capture_eval

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/workspaces",
            json={"name": "XFF Workspace"},
            headers={"X-Forwarded-For": "192.0.2.99, 198.51.100.44"},
        )
        assert r.status_code == 201
    assert len(seen_keys) == 1
    assert "198.51.100.44" in seen_keys[0]
    assert "192.0.2.99" not in seen_keys[0]


@pytest.mark.asyncio
async def test_request_log_composite_index_and_sql_overview_p95(cp_app: Any) -> None:
    index_map = {
        idx.name: [col.name for col in idx.columns] for idx in RequestLog.__table__.indexes
    }
    assert index_map.get("ix_request_logs_tenant_created") == ["tenant_id", "created_at"]

    # Seed 20 rows directly with known overheads (1.0 .. 20.0), mixed cache/routing/escalations.
    async with cp_app.state.session_factory() as session:
        for i in range(1, 21):
            cache_status = "L1_EXACT" if i == 1 else ("L2_SEMANTIC" if i == 2 else "MISS")
            escalated = i == 3
            model_served = "gpt-4o-mini" if i % 2 == 0 and i > 2 else "gpt-4o"
            session.add(
                RequestLog(
                    trace_id=f"trace-{i:03d}",
                    tenant_id="sandbox",
                    profile="balanced",
                    cache_status=cache_status,
                    model_requested="gpt-4o",
                    model_served=model_served,
                    escalated=escalated,
                    tokens_in_orig=100,
                    tokens_in_sent=0 if i <= 2 else 80,
                    tokens_out=20,
                    cost_baseline_usd=0.01,
                    cost_actual_usd=0.0 if i <= 2 else 0.005,
                    overhead_ms=float(i),
                    ttft_ms=float(i * 2),
                    total_ms=float(i * 3),
                    redaction_count=1 if i == 4 else 0,
                    diff_payload_json='{"huge":"payload"}',
                )
            )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ov = (await client.get("/api/metrics/overview?days=7")).json()
        assert ov["total_requests"] == 20
        assert ov["cache_hits_l1"] == 1
        assert ov["cache_hits_l2"] == 1
        assert ov["cache_hit_rate"] == pytest.approx(0.1, abs=1e-4)
        assert ov["tokens_orig"] == 2000
        assert ov["tokens_sent"] == 1440
        assert ov["tokens_saved"] == 560
        assert ov["cost_saved_usd"] == pytest.approx(0.11, abs=1e-6)
        assert ov["avg_overhead_ms"] == pytest.approx(10.5, abs=1e-2)
        # ceil(0.95 * 20) - 1 = 18 -> 19th item (1-based) = 19.0
        assert ov["p95_overhead_ms"] == pytest.approx(19.0, abs=1e-2)
        assert ov["avg_ttft_ms"] == pytest.approx(21.0, abs=1e-2)
        assert ov["total_redactions"] == 1
        assert ov["routing_breakdown"] == {
            "cached": 2,
            "escalated": 1,
            "fast": 9,
            "frontier": 8,
        }


@pytest.mark.asyncio
async def test_requests_server_side_search(cp_app: Any) -> None:
    async with cp_app.state.session_factory() as session:
        session.add_all(
            [
                RequestLog(
                    trace_id="alpha-trace-1",
                    tenant_id="sandbox",
                    profile="balanced",
                    cache_status="L1_EXACT",
                    model_requested="gpt-4o",
                    model_served="gpt-4o",
                    tokens_in_orig=10,
                    tokens_in_sent=0,
                ),
                RequestLog(
                    trace_id="beta-trace-2",
                    tenant_id="sandbox",
                    profile="eco",
                    cache_status="MISS",
                    model_requested="claude-sonnet-5-6",
                    model_served="claude-haiku-5-5",
                    tokens_in_orig=20,
                    tokens_in_sent=15,
                ),
                RequestLog(
                    trace_id="gamma_trace_3",
                    tenant_id="sandbox",
                    profile="quality",
                    cache_status="L2_SEMANTIC",
                    model_requested="gemini-2.5-pro",
                    model_served="gemini-2.5-flash",
                    tokens_in_orig=30,
                    tokens_in_sent=0,
                ),
            ]
        )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Matches trace_id case-insensitively.
        r_id = (await client.get("/api/requests?q=BETA")).json()
        assert r_id["total"] == 1
        assert r_id["items"][0]["trace_id"] == "beta-trace-2"

        # Matches model_requested.
        r_req = (await client.get("/api/requests?q=SONNET")).json()
        assert r_req["total"] == 1
        assert r_req["items"][0]["trace_id"] == "beta-trace-2"

        # Matches model_served.
        r_srv = (await client.get("/api/requests?q=2.5-flash")).json()
        assert r_srv["total"] == 1
        assert r_srv["items"][0]["trace_id"] == "gamma_trace_3"

        # Matches cache_status.
        r_cache = (await client.get("/api/requests?q=l1_exact")).json()
        assert r_cache["total"] == 1
        assert r_cache["items"][0]["trace_id"] == "alpha-trace-1"

        # Escapes LIKE wildcards literally ('%' should match nothing, '_' matches literal '_').
        r_pct = (await client.get("/api/requests?q=%25")).json()
        assert r_pct["total"] == 0
        r_under = (await client.get("/api/requests?q=gamma_trace")).json()
        assert r_under["total"] == 1
        assert r_under["items"][0]["trace_id"] == "gamma_trace_3"

        # Bounds query length at 120 chars.
        too_long = await client.get(f"/api/requests?q={'a' * 121}")
        assert too_long.status_code == 422


@pytest.mark.asyncio
async def test_key_roles_owner_vs_member_and_last_owner_protection(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws = (await client.post("/api/workspaces", json={"name": "RBAC WS"})).json()
        owner_hdr = {"Authorization": f"Bearer {ws['api_key']}"}
        admin_hdr = {
            "Authorization": "Bearer adm_secret_test_key",
            "X-Tenant-Id": ws["tenant_id"],
        }

        keys_initial = (await client.get("/api/keys", headers=owner_hdr)).json()
        assert len(keys_initial) == 1
        owner_key_id = keys_initial[0]["id"]
        assert keys_initial[0]["role"] == "owner"

        # Owner cannot revoke the last active owner key (nor can admin).
        last_owner_self = await client.delete(f"/api/keys/{owner_key_id}", headers=owner_hdr)
        assert last_owner_self.status_code == 400
        last_owner_admin = await client.delete(f"/api/keys/{owner_key_id}", headers=admin_hdr)
        assert last_owner_admin.status_code == 400

        # Owner mints a child key -> defaults to role="member".
        child = await client.post(
            "/api/keys",
            json={"rpm_limit": 30, "daily_budget_usd": 2.0},
            headers=owner_hdr,
        )
        assert child.status_code == 201
        child_data = child.json()
        assert child_data["role"] == "member"
        member_hdr = {"Authorization": f"Bearer {child_data['api_key']}"}

        # Member cannot mint new keys or revoke the owner key.
        assert (
            await client.post(
                "/api/keys",
                json={"rpm_limit": 10, "daily_budget_usd": 1.0},
                headers=member_hdr,
            )
        ).status_code == 403
        assert (
            await client.delete(f"/api/keys/{owner_key_id}", headers=member_hdr)
        ).status_code == 403

        # Owner can revoke the member key.
        revoked = await client.delete(f"/api/keys/{child_data['id']}", headers=owner_hdr)
        assert revoked.status_code == 200
        assert revoked.json()["revoked_at"] is not None


@pytest.mark.asyncio
async def test_non_ascii_bearer_token_returns_401(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/system/status",
            headers={"Authorization": "Bearer caf\u00e9".encode()},
        )
        assert resp.status_code == 401

```

### backend/tests/test_health.py
```py
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.main import create_app


@pytest.fixture
async def client_factory() -> AsyncIterator:
    engines = []

    async def _make(redis_client: object, db_engine: object | None = None) -> httpx.AsyncClient:
        app = create_app(Settings(_env_file=None, ENV="test"))
        if db_engine is None:
            db_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            engines.append(db_engine)
        app.state.redis = redis_client
        app.state.db_engine = db_engine
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )

    yield _make

    for engine in engines:
        await engine.dispose()


def _healthy_redis() -> AsyncMock:
    mock = AsyncMock()
    mock.ping.return_value = True
    return mock


def _failing_db() -> MagicMock:
    mock = MagicMock()
    mock.connect.side_effect = RuntimeError("db unavailable")
    return mock


async def test_health_live(client_factory) -> None:
    async with await client_factory(_healthy_redis()) as client:
        response = await client.get("/health/live")
        head_response = await client.head("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert head_response.status_code == 200


async def test_health_ready_healthy(client_factory) -> None:
    async with await client_factory(_healthy_redis()) as client:
        response = await client.get("/health/ready")
        head_response = await client.head("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "redis": "ok", "db": "ok"}
    assert head_response.status_code == 200


async def test_health_ready_redis_down(client_factory) -> None:
    redis_mock = AsyncMock()
    redis_mock.ping.side_effect = ConnectionError("redis unreachable")
    async with await client_factory(redis_mock) as client:
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "redis": "error", "db": "ok"}


async def test_health_ready_db_down(client_factory) -> None:
    async with await client_factory(_healthy_redis(), db_engine=_failing_db()) as client:
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "redis": "ok", "db": "error"}


async def test_health_ready_both_down(client_factory) -> None:
    redis_mock = AsyncMock()
    redis_mock.ping.side_effect = ConnectionError("redis unreachable")
    async with await client_factory(redis_mock, db_engine=_failing_db()) as client:
        response = await client.get("/health/ready")
        head_response = await client.head("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "redis": "error", "db": "error"}
    assert head_response.status_code == 503

```

### backend/tests/test_proxy.py
```py
import asyncio
import json
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import openai
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db.models import ApiKey, DailyUsage, RequestLog, Tenant, generate_virtual_key
from app.db.session import SANDBOX_TENANT_ID, create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.pricing import (
    PRICING_REGISTRY,
    calculate_costs,
    count_tokens,
    get_model_pricing,
    list_models,
)
from app.pipeline.telemetry import (
    TelemetryRecord,
    build_genai_attributes,
    persist_request_telemetry,
)
from app.pipeline.upstream import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    CircuitState,
    StreamMetrics,
    _pin_url_to_ip,
    execute_live_json,
    normalize_chat_completions_url,
    open_live_stream,
)

EXPECTED_BIFROST_HEADERS = {
    "x-bifrost-trace-id",
    "x-bifrost-mode",
    "x-bifrost-cache",
    "x-bifrost-model-served",
    "x-bifrost-tokens-saved",
    "x-bifrost-cost-saved-usd",
    "x-bifrost-overhead-ms",
    "x-bifrost-redactions",
}


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
async def proxy_env(tmp_path: Path) -> AsyncIterator[tuple]:
    db_path = tmp_path / "proxy.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory: async_sessionmaker = create_session_factory(engine)

    app = create_app(Settings(_env_file=None, ENV="test", SANDBOX_MODE=True))
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    redis_mock = AsyncMock()
    redis_mock.eval.return_value = [1, 1, 0]
    app.state.redis = redis_mock
    # Keep sandbox streaming tests fast without changing production default (15ms).
    app.state.sandbox_stream_delay_s = 0.0

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, session_factory

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


def test_pricing_registry_and_costs() -> None:
    expected = {
        "gpt-4o",
        "gpt-4o-mini",
        "claude-sonnet-5-6",
        "claude-haiku-5-5",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "sandbox-frontier",
        "sandbox-fast",
    }
    assert expected.issubset(PRICING_REGISTRY.keys())
    assert count_tokens("Hello Bifrost v2!", "gpt-4o") > 0

    baseline, actual = calculate_costs("gpt-4o", "gpt-4o-mini", 1_000_000, 1_000_000, 100_000)
    assert baseline == pytest.approx(3.50)
    assert actual == pytest.approx(0.21)

    # Dated/versioned model IDs resolve via longest prefix, not default gpt-4o.
    mini_dated = get_model_pricing("gpt-4o-mini-2024-07-18")
    assert mini_dated.model == "gpt-4o-mini"
    assert mini_dated.tier == "fast"
    assert mini_dated.input_per_1m == pytest.approx(0.15)
    assert mini_dated.output_per_1m == pytest.approx(0.60)

    frontier_dated = get_model_pricing("gpt-4o-2024-11-20")
    assert frontier_dated.model == "gpt-4o"
    assert frontier_dated.tier == "frontier"

    sonnet = get_model_pricing("claude-sonnet-5-6")
    haiku = get_model_pricing("claude-haiku-5-5")
    assert (sonnet.input_per_1m, sonnet.output_per_1m) == (2.00, 10.00)
    assert (haiku.input_per_1m, haiku.output_per_1m) == (0.10, 0.50)


def test_pin_url_to_ip_preserves_host_and_port() -> None:
    pinned, host, sni = _pin_url_to_ip(
        "https://api.example.com/v1/chat/completions", "93.184.216.34"
    )
    assert pinned == "https://93.184.216.34/v1/chat/completions"
    assert host == "api.example.com"
    assert sni == "api.example.com"

    pinned_v6, host_v6, sni_v6 = _pin_url_to_ip(
        "http://api.example.com:8080/v1/chat/completions", "2606:2800:220:1:248:1893:25c8:1946"
    )
    assert pinned_v6 == "http://[2606:2800:220:1:248:1893:25c8:1946]:8080/v1/chat/completions"
    assert host_v6 == "api.example.com:8080"
    assert sni_v6 == "api.example.com"


def test_genai_semantic_attributes() -> None:
    attrs = build_genai_attributes(
        TelemetryRecord(
            trace_id="abc",
            tenant_id="sandbox",
            provider="openai",
            model_requested="gpt-4o",
            model_served="gpt-4o",
            tokens_in_sent=42,
            tokens_out=18,
            finish_reasons=["stop"],
        )
    )
    assert attrs == {
        "gen_ai.system": "openai",
        "gen_ai.request.model": "gpt-4o",
        "gen_ai.response.model": "gpt-4o",
        "gen_ai.usage.input_tokens": 42,
        "gen_ai.usage.output_tokens": 18,
        "gen_ai.response.finish_reasons": ["stop"],
    }


async def test_list_models(proxy_env: tuple) -> None:
    _, client, _ = proxy_env
    resp = await client.get("/v1/models")
    assert resp.status_code == 200
    body = resp.json()
    assert body["object"] == "list"
    ids = {m["id"] for m in body["data"]}
    assert {"gpt-4o", "gpt-4o-mini", "sandbox-frontier", "sandbox-fast"}.issubset(ids)


async def test_sandbox_non_streaming_and_telemetry_persistence(proxy_env: tuple) -> None:
    _, client, session_factory = proxy_env
    payload = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Summarize HTTP/2 multiplexing."}],
    }
    resp = await client.post("/v1/chat/completions", json=payload)
    assert resp.status_code == 200
    assert EXPECTED_BIFROST_HEADERS.issubset({k.lower() for k in resp.headers.keys()})
    assert resp.headers["X-Bifrost-Mode"] == "sandbox"
    assert resp.headers["X-Bifrost-Cache"] == "MISS"
    assert resp.headers["X-Bifrost-Model-Served"] == "sandbox-frontier"
    assert resp.headers["X-Bifrost-Tokens-Saved"] == "0"
    assert resp.headers["X-Bifrost-Redactions"] == "0"

    data = resp.json()
    assert data["object"] == "chat.completion"
    assert data["model"] == "sandbox-frontier"
    assert data["choices"][0]["message"]["role"] == "assistant"
    assert data["choices"][0]["finish_reason"] == "stop"
    assert data["usage"]["total_tokens"] == (
        data["usage"]["prompt_tokens"] + data["usage"]["completion_tokens"]
    )

    trace_id = resp.headers["X-Bifrost-Trace-Id"]
    async with session_factory() as session:
        log = await session.get(RequestLog, trace_id)
        assert log is not None
        assert log.tenant_id == SANDBOX_TENANT_ID
        assert log.model_requested == "sandbox-frontier"
        assert log.model_served == "sandbox-frontier"
        assert log.cache_status == "MISS"
        assert log.tokens_out == data["usage"]["completion_tokens"]

        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.tenant_id == SANDBOX_TENANT_ID
        assert usage.requests == 1
        assert usage.cost_spent_usd > 0


async def test_sandbox_streaming_sse_and_daily_usage_increment(proxy_env: tuple) -> None:
    _, client, session_factory = proxy_env
    # First non-streaming call to verify atomic DailyUsage increment.
    r1 = await client.post(
        "/v1/chat/completions",
        json={"model": "sandbox-fast", "messages": [{"role": "user", "content": "Hello"}]},
    )
    assert r1.status_code == 200

    chunks: list[dict] = []
    saw_done = False
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "sandbox-fast",
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Stream a short response"}],
        },
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        assert EXPECTED_BIFROST_HEADERS.issubset({k.lower() for k in resp.headers.keys()})
        assert resp.headers["X-Bifrost-Mode"] == "sandbox"
        assert resp.headers["X-Bifrost-Model-Served"] == "sandbox-fast"

        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                saw_done = True
                break
            chunks.append(json.loads(raw))

    assert saw_done is True
    assert len(chunks) >= 3
    assert chunks[0]["object"] == "chat.completion.chunk"
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    text_out = "".join(
        c["choices"][0]["delta"].get("content", "") for c in chunks if c.get("choices")
    )
    assert "Bifrost Sandbox sandbox-fast" in text_out
    assert any(c.get("usage") for c in chunks)

    async with session_factory() as session:
        logs = (await session.execute(select(RequestLog))).scalars().all()
        assert len(logs) == 2
        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.requests == 2


async def test_openai_sdk_compatibility(proxy_env: tuple) -> None:
    app, _, _ = proxy_env
    sdk_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )
    sdk_client = openai.AsyncOpenAI(
        api_key="bf_sandbox",
        base_url="http://test/v1",
        http_client=sdk_http,
    )
    try:
        completion = await sdk_client.chat.completions.create(
            model="sandbox-frontier",
            messages=[{"role": "user", "content": "Ping via OpenAI SDK"}],
        )
        assert completion.model == "sandbox-frontier"
        assert completion.choices[0].message.content

        stream = await sdk_client.chat.completions.create(
            model="sandbox-fast",
            messages=[{"role": "user", "content": "Stream via OpenAI SDK"}],
            stream=True,
        )
        pieces = []
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                pieces.append(chunk.choices[0].delta.content)
        assert "sandbox-fast" in "".join(pieces)
    finally:
        await sdk_client.close()


async def test_live_byok_redacts_pii_before_upstream_and_pins_ip(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    captured: dict = {}

    def _mock_upstream(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["extensions"] = dict(request.extensions)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-live-1",
                "object": "chat.completion",
                "created": 1735689600,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Done."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22},
            },
        )

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_upstream))
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    secret_email = "alice@example.com"
    secret_key = "sk-proj-1234567890abcdefghijklmnop"

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        resp = await client.post(
            "/v1/chat/completions",
            headers={
                "X-Provider-Key": "provider-secret-key",
                "X-Upstream-URL": "https://api.example.com/v1",
            },
            json={
                "model": "gpt-4o",
                "messages": [
                    {"role": "user", "content": f"Email {secret_email} key {secret_key}"}
                ],
            },
        )

    assert resp.status_code == 200
    assert resp.headers["X-Bifrost-Mode"] == "live"
    assert resp.headers["X-Bifrost-Redactions"] == "2"

    sent_content = captured["body"]["messages"][0]["content"]
    assert secret_email not in sent_content
    assert secret_key not in sent_content
    assert "[REDACTED_EMAIL]" in sent_content
    assert "[REDACTED_API_KEY]" in sent_content

    assert captured["url"] == "https://93.184.216.34/v1/chat/completions"
    assert captured["headers"]["host"] == "api.example.com"
    assert captured["extensions"]["sni_hostname"] == "api.example.com"
    assert captured["headers"]["authorization"] == "Bearer provider-secret-key"
    assert "x-provider-key" not in captured["headers"]


async def test_live_byok_ssrf_rejected(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    called = False

    def _never_called(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_never_called))
    for bad_url in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:8080/v1"):
        resp = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "provider-key", "X-Upstream-URL": bad_url},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 400
    assert called is False


async def test_circuit_breaker_opens_falls_back_and_recovers(proxy_env: tuple) -> None:
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(
        failure_threshold=5,
        cooldown_seconds=30.0,
        clock=clock,
    )
    breaker = registry.get("openai")

    for _ in range(4):
        assert await breaker.before_request() is True
        await breaker.record_failure()
        assert breaker.state == CircuitState.CLOSED

    assert await breaker.before_request() is True
    await breaker.record_failure()
    assert breaker.state == CircuitState.OPEN

    with pytest.raises(CircuitOpenError):
        await registry.acquire_target("openai", "gpt-4o")

    # Fallback target succeeds while primary is open.
    fb_provider, fb_model, fb_breaker = await registry.acquire_target(
        "openai", "gpt-4o", extra_fallbacks=[("anthropic", "claude-haiku-5-5")]
    )
    assert (fb_provider, fb_model) == ("anthropic", "claude-haiku-5-5")
    await fb_breaker.record_success()

    # Cooldown elapses -> HALF_OPEN -> success closes breaker.
    clock.advance(30.0)
    assert await breaker.before_request() is True
    assert breaker.state == CircuitState.HALF_OPEN
    await breaker.record_success()
    assert breaker.state == CircuitState.CLOSED

    # Verify HTTP 503 via proxy route after 5 consecutive upstream 500s.
    app, client, _ = proxy_env
    app.state.circuit_breakers = CircuitBreakerRegistry(
        failure_threshold=5, cooldown_seconds=30.0, clock=clock
    )
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="boom"))
    )
    for _ in range(5):
        r = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "provider-key"},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r.status_code == 500

    open_resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "provider-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert open_resp.status_code == 503
    assert "Retry-After" in open_resp.headers


def test_normalize_url_preserves_query_and_fragment() -> None:
    url = normalize_chat_completions_url(
        "https://api.example.com/v1/chat/completions?api-version=2025-01-01#frag"
    )
    assert url == "https://api.example.com/v1/chat/completions?api-version=2025-01-01#frag"
    base_url = normalize_chat_completions_url("https://api.example.com/v1?key=abc#top")
    assert base_url == "https://api.example.com/v1/chat/completions?key=abc#top"


async def test_invalid_upstream_url_in_half_open_keeps_breaker_open(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    app.state.circuit_breakers = registry
    breaker = registry.get("openai")
    await breaker.record_failure()
    assert breaker.state == CircuitState.OPEN

    clock.advance(10.0)
    resp = await client.post(
        "/v1/chat/completions",
        headers={
            "X-Provider-Key": "provider-key",
            "X-Upstream-URL": "http://127.0.0.1:8080/v1",
        },
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False


async def test_live_4xx_does_not_persist_spend(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                400,
                json={
                    "error": {"message": "bad request"},
                    "usage": {"prompt_tokens": 500, "completion_tokens": 100},
                },
            )
        )
    )
    resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "provider-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    async with session_factory() as session:
        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.cost_spent_usd == 0.0


async def test_streaming_cache_miss_reports_cost_saved_header(proxy_env: tuple) -> None:
    app, client, _ = proxy_env

    class _FastStubRouter:
        is_loaded = True

        def needs_embedding(self, **_kwargs: object) -> bool:
            return False

        async def route(self, *_args: object, **_kwargs: object) -> object:
            from app.pipeline.router import RoutingDecision

            return RoutingDecision(
                tier="fast",
                model_served="gpt-4o-mini",
                complexity_score=0.1,
                escalated=False,
                reason="below_threshold",
            )

    app.state.router = _FastStubRouter()
    app.state.sandbox_stream_delay_s = 0.0

    async with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "gpt-4o",
            "stream": True,
            "messages": [{"role": "user", "content": "What is the capital of France?"}],
        },
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["X-Bifrost-Cache"] == "MISS"
        assert resp.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        assert float(resp.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0
        body = await resp.aread()
        assert b"data: [DONE]" in body


async def test_custom_upstream_failures_do_not_open_global_breaker(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=5, cooldown_seconds=30.0, clock=clock)
    app.state.circuit_breakers = registry
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="custom boom"))
    )
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        for _ in range(5):
            r = await client.post(
                "/v1/chat/completions",
                headers={
                    "X-Provider-Key": "provider-key",
                    "X-Upstream-URL": "https://flaky-custom.example.com/v1",
                },
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r.status_code == 500

        # Next request to that same custom host hits its own open breaker (503).
        custom_open = await client.post(
            "/v1/chat/completions",
            headers={
                "X-Provider-Key": "provider-key",
                "X-Upstream-URL": "https://flaky-custom.example.com/v1",
            },
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert custom_open.status_code == 503

    global_openai = registry.get("openai")
    assert global_openai.state == CircuitState.CLOSED
    assert global_openai.consecutive_failures == 0
    # Shared provider snapshot must not expose custom upstream hosts.
    assert "openai:flaky-custom.example.com" not in registry.snapshot()


async def test_cancelled_error_pre_header_releases_half_open_probe() -> None:
    clock = _FakeClock()
    payload = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]}
    target_url = "https://api.openai.com/v1/chat/completions"

    async def _cancel_send(*_args: object, **_kwargs: object) -> httpx.Response:
        raise asyncio.CancelledError

    fake_client = httpx.AsyncClient()
    fake_client.send = _cancel_send  # type: ignore[method-assign]
    try:
        # Case 1: execute_live_json
        b1 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b1.record_failure()
        clock.advance(10.0)
        assert await b1.before_request() is True
        assert b1.state == CircuitState.HALF_OPEN
        with pytest.raises(asyncio.CancelledError):
            await execute_live_json(
                fake_client, b1, payload=payload, api_key="k", target_url=target_url, pinned_ip=None
            )
        assert b1.state == CircuitState.OPEN
        assert b1._probe_in_flight is False

        # Case 2: open_live_stream
        b2 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b2.record_failure()
        clock.advance(10.0)
        assert await b2.before_request() is True
        assert b2.state == CircuitState.HALF_OPEN
        metrics = StreamMetrics(model_served="gpt-4o")
        with pytest.raises(asyncio.CancelledError):
            await open_live_stream(
                fake_client,
                b2,
                payload=payload,
                api_key="k",
                target_url=target_url,
                pinned_ip=None,
                metrics=metrics,
                request_start=0.0,
            )
        assert b2.state == CircuitState.OPEN
        assert b2._probe_in_flight is False
    finally:
        await fake_client.aclose()


def test_legacy_anthropic_models_classify_via_get_model_pricing_only() -> None:
    listed_ids = {m["id"] for m in list_models()}
    for legacy_id in ("claude-3-5-haiku", "claude-3-5-sonnet"):
        assert legacy_id not in PRICING_REGISTRY
        assert legacy_id not in listed_ids

    assert get_model_pricing("claude-3-5-haiku").tier == "fast"
    assert get_model_pricing("claude-3-5-haiku-20241022").tier == "fast"
    assert get_model_pricing("claude-3-5-sonnet").tier == "frontier"


async def test_reserve_budget_429_and_cancel_release_half_open_probe(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    async with session_factory() as session:
        tenant = Tenant(name="Probe Co", daily_budget_usd=5.0)
        session.add(tenant)
        await session.flush()
        raw_key, key_prefix, key_hash = generate_virtual_key()
        session.add(
            ApiKey(
                tenant_id=tenant.id,
                key_prefix=key_prefix,
                key_hash=key_hash,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    app.state.circuit_breakers = registry
    breaker = registry.get("openai")
    await breaker.record_failure()
    clock.advance(10.0)

    from fastapi import HTTPException

    with patch(
        "app.routes.proxy.reserve_daily_budget",
        new=AsyncMock(side_effect=HTTPException(status_code=429, detail="budget exceeded")),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {raw_key}",
                "X-Provider-Key": "provider-key",
            },
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert resp.status_code == 429
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False

    # Also verify CancelledError releases the HALF_OPEN probe synchronously.
    with patch(
        "app.routes.proxy.reserve_daily_budget",
        new=AsyncMock(side_effect=asyncio.CancelledError()),
    ):
        with pytest.raises(asyncio.CancelledError):
            await client.post(
                "/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {raw_key}",
                    "X-Provider-Key": "provider-key",
                },
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False


async def test_live_stream_read_error_settles_reservation_once() -> None:
    from app.routes.proxy import _stream_bg, _wrap_live_stream

    reconcile_mock = AsyncMock()
    ctx = {
        "redis": object(),
        "tenant_id": "t-stream",
        "budget_reservation": ("2026-12-28", 1.50),
        "budget_settled": False,
        "accounting_date": "2026-12-28",
        "model_requested": "gpt-4o",
        "tokens_in_orig": 10,
        "overhead_ms": 1.0,
        "stage_timings": {},
        "session_factory": None,
        "cache": None,
        "bypass": True,
        "is_anon_byok": False,
        "upstream_host": "",
        "trace_id": "trace-stream-err",
        "cache_status": "BYPASS",
        "profile": "balanced",
        "similarity_score": None,
        "redaction_count": 0,
        "diff_payload": {},
        "redacted_messages": [],
        "cache_params": {},
        "miss_vector": None,
    }
    metrics = StreamMetrics(model_served="gpt-4o", input_tokens=10)

    async def _failing_stream() -> AsyncIterator[bytes]:
        yield b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
        raise httpx.ReadError("boom")

    with patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_mock):
        wrapped = _wrap_live_stream(_failing_stream(), ctx, status_code=200, metrics=metrics)
        with pytest.raises(httpx.ReadError):
            async for _ in wrapped:
                pass
        assert reconcile_mock.await_count == 1
        from app.pipeline.pricing import calculate_cost

        expected_input_cost = calculate_cost("gpt-4o", 10, 0)
        assert reconcile_mock.await_args.args == (
            ctx["redis"], "t-stream", "2026-12-28", 1.50, expected_input_cost
        )

        # Calling background task afterward must NOT double-settle.
        bg = _stream_bg(
            ctx,
            req_start=0.0,
            upstream_start=0.0,
            provider="openai",
            status_code=200,
            metrics=metrics,
        )
        await bg()
        assert reconcile_mock.await_count == 1

    # Zero input tokens on mid-stream abort keeps the full reservation (no refund to 0.0).
    reconcile_zero = AsyncMock()
    ctx_zero = {**ctx, "budget_reservation": ("2026-12-28", 1.50), "budget_settled": False}
    metrics_zero = StreamMetrics(model_served="gpt-4o", input_tokens=0)
    with patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_zero):
        wrapped_zero = _wrap_live_stream(
            _failing_stream(), ctx_zero, status_code=200, metrics=metrics_zero
        )
        with pytest.raises(httpx.ReadError):
            async for _ in wrapped_zero:
                pass
        assert reconcile_zero.await_count == 1
        assert reconcile_zero.await_args.args == (
            ctx_zero["redis"], "t-stream", "2026-12-28", 1.50, 1.50
        )


async def test_telemetry_uses_accounting_date(proxy_env: tuple) -> None:
    _, _, session_factory = proxy_env
    await persist_request_telemetry(
        session_factory,
        TelemetryRecord(
            trace_id="trace-acct-date",
            tenant_id=SANDBOX_TENANT_ID,
            provider="sandbox",
            model_requested="sandbox-fast",
            model_served="sandbox-fast",
            tokens_in_orig=10,
            tokens_in_sent=10,
            tokens_out=5,
            cost_baseline_usd=0.01,
            cost_actual_usd=0.005,
            accounting_date="2026-01-15",
        ),
    )
    async with session_factory() as session:
        usage = await session.get(DailyUsage, (SANDBOX_TENANT_ID, "2026-01-15"))
        assert usage is not None
        assert usage.requests == 1
        assert usage.cost_spent_usd == pytest.approx(0.005)


async def test_live_byok_anthropic_without_upstream_url_rejected_400(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "sk-ant-test-key"},
        json={
            "model": "claude-sonnet-5-6",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 400
    assert (
        resp.json()["detail"]
        == "Native Anthropic /v1/messages is not yet supported in Live BYOK; "
        "provide an OpenAI-compatible X-Upstream-URL (e.g. OpenRouter)."
    )


async def test_sandbox_stream_disconnect_settles_reservation(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    raw_key, key_prefix, key_hash = generate_virtual_key()
    async with session_factory() as session:
        session.add(Tenant(id="ws-sandbox-stream", name="WS Sandbox Stream"))
        await session.flush()
        session.add(
            ApiKey(
                tenant_id="ws-sandbox-stream",
                key_prefix=key_prefix,
                key_hash=key_hash,
                rpm_limit=60,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    async def _aborted_sandbox_stream(*args: object, **kwargs: object) -> AsyncIterator[bytes]:
        yield b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
        raise httpx.ReadError("simulated disconnect")

    reconcile_mock = AsyncMock()
    with (
        patch(
            "app.routes.proxy.reserve_daily_budget",
            new=AsyncMock(return_value=("2026-12-29", 0.25)),
        ),
        patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_mock),
        patch("app.routes.proxy.stream_sandbox_completion", new=_aborted_sandbox_stream),
    ):
        with pytest.raises(httpx.ReadError):
            async with client.stream(
                "POST",
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {raw_key}"},
                json={
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "Explain TCP briefly."}],
                    "stream": True,
                },
            ) as resp:
                assert resp.status_code == 200
                async for _ in resp.aiter_bytes():
                    pass
    assert reconcile_mock.await_count == 1
    assert reconcile_mock.await_args.args[1:4] == ("ws-sandbox-stream", "2026-12-29", 0.25)
    assert 0.0 < reconcile_mock.await_args.args[4] < 0.25

```

### backend/tests/test_router.py
```py
import json
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from httpx import ASGITransport
from sqlalchemy import select

from app.config import Settings
from app.db.models import RequestLog
from app.main import create_app
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EMBEDDING_DIM, EmbeddingEngine
from app.pipeline.pricing import calculate_costs
from app.pipeline.router import (
    DEFAULT_ROUTER_MODEL_PATH,
    ESCALATION_MARGIN,
    PROFILE_THRESHOLDS,
    TOTAL_FEATURE_DIM,
    ComplexityRouter,
    build_feature_vector,
    decide_route,
    extract_structural_features,
    resolve_tier_model,
)

SIMPLE_PROMPT = [{"role": "user", "content": "What is the capital of France?"}]
COMPLEX_PROMPT = [
    {
        "role": "user",
        "content": (
            "Design a multi-region distributed rate limiter handling 2M req/s with "
            "Raft consensus and prove the consistency trade-offs under network partitions.\n"
            "```python\nasync def check(key):\n    return await redis.eval(SCRIPT, 1, key)\n```"
        ),
    }
]


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        return 0

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        return []

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


class _StubRouter:
    def __init__(self, score: float) -> None:
        self._score = score
        self.is_loaded = True

    def needs_embedding(
        self,
        *,
        model_requested: str,
        tools: Any = None,
        route_mode: str | None = None,
    ) -> bool:
        return not tools and (route_mode or "").lower() != "pinned"

    async def route(
        self,
        embedding_vec: Any,
        messages: Any,
        *,
        model_requested: str,
        profile: str | None = "balanced",
        tools: Any = None,
        route_mode: str | None = None,
        token_count: int | None = None,
    ) -> Any:
        return decide_route(
            model_requested=model_requested,
            profile=profile,
            complexity_score=self._score,
            tools=tools,
            route_mode=route_mode,
        )


def test_structural_features_and_vector_bounds() -> None:
    feats = extract_structural_features(COMPLEX_PROMPT)
    assert len(feats) == 6
    assert all(0.0 <= v <= 1.0 for v in feats)
    assert feats[1] == 1.0  # has_code_block
    assert feats[4] > 0.0  # reasoning_keyword_density

    simple_feats = extract_structural_features(SIMPLE_PROMPT)
    assert simple_feats[1] == 0.0
    assert simple_feats[4] == 0.0

    emb = np.ones(EMBEDDING_DIM, dtype=np.float32)
    vec = build_feature_vector(emb, COMPLEX_PROMPT)
    assert vec.shape == (TOTAL_FEATURE_DIM,)
    assert vec.dtype == np.float32


def test_model_tier_mapping() -> None:
    assert resolve_tier_model("gpt-4o", "fast") == "gpt-4o-mini"
    assert resolve_tier_model("gpt-4o-2024-11-20", "fast") == "gpt-4o-mini"
    assert resolve_tier_model("claude-sonnet-5-6", "fast") == "claude-haiku-5-5"
    assert resolve_tier_model("gemini-2.5-pro", "fast") == "gemini-2.5-flash"
    assert resolve_tier_model("sandbox-frontier", "fast") == "sandbox-fast"
    assert resolve_tier_model("custom-local-model", "fast") == "custom-local-model"

    dated_fast = decide_route(
        model_requested="gpt-4o-mini-2024-07-18",
        profile="quality",
        complexity_score=0.95,
    )
    assert dated_fast.tier == "fast"
    assert dated_fast.model_served == "gpt-4o-mini-2024-07-18"
    assert dated_fast.reason == "fast_model_requested"


def test_profile_thresholds_and_escalation_band() -> None:
    # Mid score 0.45: eco (0.72) -> fast; quality (0.25) -> frontier.
    eco = decide_route(
        model_requested="gpt-4o",
        profile="eco",
        complexity_score=0.45,
    )
    assert eco.tier == "fast"
    assert eco.model_served == "gpt-4o-mini"
    assert eco.escalated is False

    quality = decide_route(
        model_requested="gpt-4o",
        profile="quality",
        complexity_score=0.45,
    )
    assert quality.tier == "frontier"
    assert quality.model_served == "gpt-4o"
    assert quality.escalated is False

    # Uncertain band for balanced (0.42 <= score < 0.50) escalates to frontier.
    borderline = decide_route(
        model_requested="gpt-4o",
        profile="balanced",
        complexity_score=PROFILE_THRESHOLDS["balanced"] - (ESCALATION_MARGIN / 2),
    )
    assert borderline.tier == "frontier"
    assert borderline.model_served == "gpt-4o"
    assert borderline.escalated is True
    assert borderline.reason == "low_confidence_escalation"


def test_pinned_and_tools_and_fast_model_overrides() -> None:
    pinned = decide_route(
        model_requested="gpt-4o",
        profile="aggressive",
        complexity_score=0.05,
        route_mode="pinned",
    )
    assert pinned.model_served == "gpt-4o"
    assert pinned.escalated is False
    assert pinned.reason == "route_pinned"

    with_tools = decide_route(
        model_requested="gpt-4o",
        profile="eco",
        complexity_score=0.05,
        tools=[{"type": "function", "function": {"name": "search"}}],
    )
    assert with_tools.tier == "frontier"
    assert with_tools.model_served == "gpt-4o"
    assert with_tools.escalated is True
    assert with_tools.reason == "tools_present"

    fast_direct = decide_route(
        model_requested="gpt-4o-mini",
        profile="quality",
        complexity_score=0.95,
    )
    assert fast_direct.tier == "fast"
    assert fast_direct.model_served == "gpt-4o-mini"
    assert fast_direct.escalated is False
    assert fast_direct.reason == "fast_model_requested"


def test_simple_routing_reduces_cost() -> None:
    cost_base, cost_actual = calculate_costs("gpt-4o", "gpt-4o-mini", 100, 100, 200)
    assert cost_actual < cost_base


@pytest.mark.asyncio
async def test_onnx_router_loads_and_runs_under_10ms() -> None:
    assert DEFAULT_ROUTER_MODEL_PATH.is_file(), (
        f"Missing {DEFAULT_ROUTER_MODEL_PATH}; run `python ml/train_router.py` first."
    )
    router = await ComplexityRouter.create(DEFAULT_ROUTER_MODEL_PATH)
    assert router.is_loaded

    embedder = await EmbeddingEngine.create(use_test_fallback=False)
    simple_vec = await embedder.embed("user: What is the capital of France?")
    complex_vec = await embedder.embed(f"user: {COMPLEX_PROMPT[0]['content']}")

    # Warm-up inference call.
    await router.route(simple_vec, SIMPLE_PROMPT, model_requested="gpt-4o", profile="balanced")

    t0 = time.perf_counter()
    simple_decision = await router.route(
        simple_vec, SIMPLE_PROMPT, model_requested="gpt-4o", profile="balanced"
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 10.0, f"Router inference too slow: {elapsed_ms:.2f}ms"
    assert simple_decision.tier == "fast"
    assert simple_decision.model_served == "gpt-4o-mini"

    complex_decision = await router.route(
        complex_vec, COMPLEX_PROMPT, model_requested="gpt-4o", profile="balanced"
    )
    assert complex_decision.tier == "frontier"
    assert complex_decision.model_served == "gpt-4o"


@pytest.fixture
async def router_app(tmp_path: Path) -> AsyncIterator[Any]:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'router_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=True,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        fake_redis = _FakeRedis()
        app.state.redis = fake_redis
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(redis_client=fake_redis, embedder=app.state.embedder)
        app.state.sandbox_stream_delay_s = 0.0
        yield app


@pytest.mark.asyncio
async def test_proxy_wires_router_headers_and_telemetry(router_app: Any) -> None:
    transport = ASGITransport(app=router_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Low score routes gpt-4o -> gpt-4o-mini with positive cost savings.
        router_app.state.router = _StubRouter(score=0.12)
        r1 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": SIMPLE_PROMPT},
            headers={"X-Bifrost-Cache-Bypass": "true"},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        assert r1.headers["X-Bifrost-Complexity-Score"] == "0.1200"
        assert r1.headers["X-Bifrost-Escalated"] == "false"
        assert float(r1.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0

        # Pinned route header prevents downgrade.
        r2 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": SIMPLE_PROMPT},
            headers={"X-Bifrost-Cache-Bypass": "true", "X-Bifrost-Route": "pinned"},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r2.headers["X-Bifrost-Escalated"] == "false"

        # Tools force escalation even with low complexity score.
        r3 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": SIMPLE_PROMPT,
                "tools": [{"type": "function", "function": {"name": "lookup"}}],
            },
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r3.headers["X-Bifrost-Escalated"] == "true"

        # Legacy functions field also bypasses cache and escalates to frontier.
        r4 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": SIMPLE_PROMPT,
                "functions": [{"name": "lookup", "parameters": {"type": "object"}}],
            },
        )
        assert r4.status_code == 200
        assert r4.headers["X-Bifrost-Cache"] == "BYPASS"
        assert r4.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r4.headers["X-Bifrost-Escalated"] == "true"

    # Confirm telemetry persisted route_ms, model_served, escalated, and cost savings.
    async with router_app.state.session_factory() as session:
        rows = (await session.execute(select(RequestLog))).scalars().all()
        by_trace = {row.trace_id: row for row in rows}

        log1 = by_trace[r1.headers["X-Bifrost-Trace-Id"]]
        assert log1.model_requested == "gpt-4o"
        assert log1.model_served == "gpt-4o-mini"
        assert log1.escalated is False
        assert log1.cost_actual_usd < log1.cost_baseline_usd
        assert "route_ms" in json.loads(log1.stage_timings_json)

        log3 = by_trace[r3.headers["X-Bifrost-Trace-Id"]]
        assert log3.escalated is True
        assert log3.model_served == "gpt-4o"

```

### backend/tests/test_security.py
```py
import re
import socket
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import (
    ApiKey,
    DailyUsage,
    Tenant,
    generate_virtual_key,
    hash_api_key,
)
from app.db.session import (
    SANDBOX_TENANT_ID,
    create_engine,
    create_session_factory,
    init_db,
)
from app.main import _scrub_sensitive_headers, create_app
from app.pipeline.guard import (
    BUDGET_TTL_SECONDS,
    MAX_BODY_SIZE_BYTES,
    AuthContext,
    authenticate_api_key,
    check_daily_budget,
    check_rate_limit,
    reconcile_daily_budget,
    reserve_daily_budget,
    validate_upstream_url,
)
from app.pipeline.redactor import (
    REDACTED_API_KEY,
    REDACTED_CARD,
    REDACTED_EMAIL,
    REDACTED_JWT,
    REDACTED_PASSWORD,
    REDACTED_PHONE,
    REDACTED_PRIVATE_KEY,
    redact_text,
)
from app.routes.proxy import _redact_messages


@pytest.fixture
async def db_session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    async with factory() as session:
        yield session
    await engine.dispose()


async def test_sqlite_wal_and_sandbox_seed(tmp_path: Path) -> None:
    db_path = tmp_path / "wal.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    # Idempotent re-init must not fail or duplicate sandbox tenant.
    await init_db(engine, sandbox_mode=True)

    async with engine.connect() as conn:
        mode = (await conn.execute(text("PRAGMA journal_mode"))).scalar_one()
    assert str(mode).lower() == "wal"

    factory = create_session_factory(engine)
    async with factory() as session:
        tenants = (await session.execute(select(Tenant))).scalars().all()
    assert [t.id for t in tenants] == [SANDBOX_TENANT_ID]
    await engine.dispose()


async def test_virtual_key_generation_and_auth(db_session: AsyncSession) -> None:
    tenant = Tenant(name="Acme Corp", daily_budget_usd=10.0)
    db_session.add(tenant)
    await db_session.flush()

    raw_key, key_prefix, key_hash = generate_virtual_key()
    assert re.fullmatch(r"bf_live_[0-9a-f]{8}_[0-9a-f]{32}", raw_key)
    assert raw_key.startswith(key_prefix)
    assert key_hash == hash_api_key(raw_key)
    assert raw_key != key_hash

    api_key = ApiKey(
        tenant_id=tenant.id,
        key_prefix=key_prefix,
        key_hash=key_hash,
        rpm_limit=30,
        daily_budget_usd=7.5,
    )
    db_session.add(api_key)
    await db_session.commit()

    # Confirm the raw key is never stored in any column of ApiKey.
    stored = await db_session.get(ApiKey, api_key.id)
    assert stored is not None
    assert stored.key_hash == key_hash
    assert raw_key not in {stored.id, stored.tenant_id, stored.key_prefix, stored.key_hash}

    auth = await authenticate_api_key(
        f"Bearer {raw_key}", session=db_session, sandbox_mode=False
    )
    assert auth.tenant_id == tenant.id
    assert auth.key_id == api_key.id
    assert auth.rpm_limit == 30
    assert auth.daily_budget_usd == 7.5
    assert auth.is_sandbox is False


async def test_revoked_and_unknown_key_rejected(db_session: AsyncSession) -> None:
    tenant = Tenant(name="Revoked Co")
    db_session.add(tenant)
    await db_session.flush()

    raw_key, key_prefix, key_hash = generate_virtual_key()
    db_session.add(
        ApiKey(
            tenant_id=tenant.id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            revoked_at=datetime.now(UTC),
        )
    )
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await authenticate_api_key(f"Bearer {raw_key}", session=db_session, sandbox_mode=True)
    assert exc.value.status_code == 401

    unknown_key, _, _ = generate_virtual_key()
    with pytest.raises(HTTPException) as exc:
        await authenticate_api_key(
            f"Bearer {unknown_key}", session=db_session, sandbox_mode=True
        )
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        await authenticate_api_key(None, session=db_session, sandbox_mode=False)
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        await authenticate_api_key("Bearer bf_sandbox", session=db_session, sandbox_mode=False)
    assert exc.value.status_code == 401


async def test_sandbox_auth_resolution(db_session: AsyncSession) -> None:
    auth_empty = await authenticate_api_key(None, session=db_session, sandbox_mode=True)
    auth_token = await authenticate_api_key(
        "Bearer bf_sandbox", session=db_session, sandbox_mode=True
    )
    assert auth_empty.tenant_id == SANDBOX_TENANT_ID
    assert auth_empty.is_sandbox is True
    assert auth_token.tenant_id == SANDBOX_TENANT_ID
    assert auth_token.is_sandbox is True


async def test_body_size_limit_content_length_and_streamed() -> None:
    app = create_app(Settings(_env_file=None, ENV="test"))
    oversized = b"x" * (MAX_BODY_SIZE_BYTES + 1)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp_cl = await client.post("/health/live", content=oversized)
        assert resp_cl.status_code == 413

        async def _stream() -> AsyncIterator[bytes]:
            chunk = b"y" * (512 * 1024)
            for _ in range(5):
                yield chunk

        resp_stream = await client.post("/health/live", content=_stream())
        assert resp_stream.status_code == 413

        resp_ok = await client.get("/health/live")
        assert resp_ok.status_code == 200


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8080/v1/chat/completions",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/v1/models",
        "http://100.64.0.1/api",
        "http://100.127.255.254/api",
        "http://172.16.0.1/api",
        "http://192.168.1.10/api",
        "http://[::1]:8000/",
        "http://[fe80::1]/",
        "http://localhost:11434/api/chat",
        "file:///etc/passwd",
        "ftp://example.com/model",
    ],
)
async def test_ssrf_blocks_unsafe_urls(blocked_url: str) -> None:
    with pytest.raises(ValueError):
        await validate_upstream_url(blocked_url)


async def test_ssrf_allows_public_ip_and_resolved_host() -> None:
    public_url = "https://93.184.216.34/v1/chat/completions"
    assert await validate_upstream_url(public_url) == public_url

    fake_addrinfo = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    ]
    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        assert (
            await validate_upstream_url("https://api.example.com/v1/chat/completions")
            == "https://api.example.com/v1/chat/completions"
        )


async def test_ssrf_blocks_dns_rebinding_to_private_ip() -> None:
    private_addrinfo = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80)),
    ]
    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=private_addrinfo)):
        with pytest.raises(ValueError):
            await validate_upstream_url("https://evil.example.com/v1/chat/completions")


def test_redactor_scrubs_all_patterns() -> None:
    openai_key = "sk-" + "proj-1234567890abcdefghijklmnop"
    anthropic_key = "sk-ant-" + "api03-1234567890abcdefghijklmnop"
    google_key = "AIza" + "Sy" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q"
    groq_key = "gsk_" + ("aB1cD2eF3g" * 4)
    openrouter_key = "sk-or-v1-" + ("0123456789abcdef" * 4)
    bifrost_key, _, _ = generate_virtual_key()
    aws_key = "AKIAIOSFODNN7EXAMPLE"
    aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4ifQ."
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    email = "alice@example.com"
    phone = "+1-555-234-5678"
    valid_card = "4532-0151-1283-0366"
    invalid_card = "4532-0151-1283-0367"

    sample = (
        f"openai={openai_key} anthropic={anthropic_key} google={google_key} "
        f"groq={groq_key} openrouter={openrouter_key} bifrost={bifrost_key} "
        f"aws={aws_key} aws_secret_access_key={aws_secret} jwt={jwt} "
        f"email={email} phone={phone} card={valid_card} not_card={invalid_card}"
    )

    res = redact_text(sample)

    for secret in (
        openai_key,
        anthropic_key,
        google_key,
        groq_key,
        openrouter_key,
        bifrost_key,
        aws_key,
        aws_secret,
        jwt,
    ):
        assert secret not in res.redacted_text
    assert email not in res.redacted_text
    assert phone not in res.redacted_text
    assert valid_card not in res.redacted_text
    # Non-Luhn number must remain untouched.
    assert invalid_card in res.redacted_text

    assert REDACTED_API_KEY in res.redacted_text
    assert REDACTED_JWT in res.redacted_text
    assert REDACTED_EMAIL in res.redacted_text
    assert REDACTED_PHONE in res.redacted_text
    assert REDACTED_CARD in res.redacted_text
    assert res.count == 12
    assert set(res.tags) == {"API_KEY", "JWT", "EMAIL", "PHONE", "CARD"}


def test_structlog_processor_scrubs_provider_key_header() -> None:
    event = {
        "event": "upstream_request",
        "X-Provider-Key": "sk-secret-value",
        "headers": {"x-provider-key": "sk-secret-nested", "Authorization": "Bearer bf_live_123"},
    }
    scrubbed = _scrub_sensitive_headers(None, "info", event)
    assert scrubbed["X-Provider-Key"] == "[REDACTED]"
    assert scrubbed["headers"]["x-provider-key"] == "[REDACTED]"
    assert scrubbed["headers"]["Authorization"] == "[REDACTED]"


async def test_rate_limit_enforced_and_fails_open() -> None:
    auth = AuthContext(
        tenant_id="t1", key_id="k1", rpm_limit=2, daily_budget_usd=5.0, is_sandbox=False
    )

    redis_ok = AsyncMock()
    redis_ok.eval.return_value = [1, 1, 0]
    await check_rate_limit(redis_ok, auth)

    redis_blocked = AsyncMock()
    redis_blocked.eval.return_value = [0, 2, 17]
    with pytest.raises(HTTPException) as exc:
        await check_rate_limit(redis_blocked, auth)
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "17"

    # Redis unreachable must fail open, never 500.
    redis_down = AsyncMock()
    redis_down.eval.side_effect = ConnectionError("redis down")
    await check_rate_limit(redis_down, auth)
    await check_rate_limit(None, auth)


async def test_daily_budget_cap_enforced(db_session: AsyncSession) -> None:
    tenant = Tenant(name="Budget Co", daily_budget_usd=1.0)
    db_session.add(tenant)
    await db_session.flush()

    auth = AuthContext(
        tenant_id=tenant.id, key_id="k1", rpm_limit=60, daily_budget_usd=1.0, is_sandbox=False
    )
    now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)

    # Under budget -> allowed.
    db_session.add(
        DailyUsage(
            tenant_id=tenant.id,
            date="2026-12-28",
            requests=10,
            cache_hits=2,
            tokens_saved=500,
            cost_saved_usd=0.2,
            cost_spent_usd=0.5,
        )
    )
    await db_session.commit()
    spent, snap_date = await check_daily_budget(db_session, auth, now=now)
    assert spent == pytest.approx(0.5)
    assert snap_date == "2026-12-28"

    # At budget cap -> 429 with Retry-After and budget message.
    usage = await db_session.get(DailyUsage, (tenant.id, "2026-12-28"))
    assert usage is not None
    usage.cost_spent_usd = 1.0
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await check_daily_budget(db_session, auth, now=now)
    assert exc.value.status_code == 429
    assert "budget" in exc.value.detail.lower()
    assert int(exc.value.headers["Retry-After"]) == 12 * 3600


async def test_sandbox_ignores_daily_budget_cap(db_session: AsyncSession) -> None:
    sandbox_auth = AuthContext(
        tenant_id=SANDBOX_TENANT_ID,
        key_id=None,
        rpm_limit=60,
        daily_budget_usd=5.0,
        is_sandbox=True,
    )
    now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
    db_session.add(
        DailyUsage(
            tenant_id=SANDBOX_TENANT_ID,
            date="2026-12-28",
            requests=100,
            cache_hits=0,
            tokens_saved=0,
            cost_saved_usd=0.0,
            cost_spent_usd=9.50,
        )
    )
    await db_session.commit()
    # Simulated sandbox spend exceeding $5.00 must never return 429.
    spent, snap_date = await check_daily_budget(db_session, sandbox_auth, now=now)
    assert spent == 0.0
    assert snap_date == "2026-12-28"


async def test_security_headers_and_csp_skip_docs() -> None:
    app = create_app(
        Settings(_env_file=None, ENV="test", CORS_ORIGINS=["http://localhost:5173"])
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/health/live")
        assert resp.status_code == 200
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert (
            resp.headers["content-security-policy"]
            == "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )

        # Oversized 413 response must also carry OWASP security headers.
        resp_413 = await client.post("/health/live", content=b"x" * (MAX_BODY_SIZE_BYTES + 1))
        assert resp_413.status_code == 413
        assert resp_413.headers["x-content-type-options"] == "nosniff"
        assert resp_413.headers["x-frame-options"] == "DENY"

        # Swagger/OpenAPI routes skip strict CSP so interactive docs continue to work.
        docs_resp = await client.get("/docs")
        assert docs_resp.status_code == 200
        assert "content-security-policy" not in docs_resp.headers
        assert docs_resp.headers["x-content-type-options"] == "nosniff"

        openapi_resp = await client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        assert "content-security-policy" not in openapi_resp.headers


async def test_cors_uses_explicit_methods_and_headers() -> None:
    app = create_app(
        Settings(_env_file=None, ENV="test", CORS_ORIGINS=["http://localhost:5173"])
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        ok_preflight = await client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, X-Provider-Key",
            },
        )
        assert ok_preflight.status_code == 200
        allowed_methods = {
            m.strip().upper()
            for m in ok_preflight.headers.get("access-control-allow-methods", "").split(",")
            if m.strip()
        }
        assert "*" not in allowed_methods
        assert allowed_methods == {"GET", "POST", "DELETE", "OPTIONS"}

        allowed_headers = {
            h.strip().lower()
            for h in ok_preflight.headers.get("access-control-allow-headers", "").split(",")
            if h.strip()
        }
        assert "*" not in allowed_headers
        assert "authorization" in allowed_headers
        assert "x-provider-key" in allowed_headers

        bad_method = await client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
            },
        )
        assert bad_method.status_code == 400

        bad_header = await client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-Disallowed-Custom-Header",
            },
        )
        assert bad_header.status_code == 400


def test_redactor_linear_time_paths_and_new_secrets() -> None:
    # (a) No quadratic backtracking on alternating word/delimiter or adversarial -eyJ input.
    start = time.perf_counter()
    res_perf = redact_text("a-" * 20000)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 100.0
    assert res_perf.count == 0

    start = time.perf_counter()
    res_jwt_perf = redact_text("-eyJ" * 25000)
    jwt_elapsed_ms = (time.perf_counter() - start) * 1000
    assert jwt_elapsed_ms < 100.0
    assert res_jwt_perf.count == 0

    # Normal file paths must not be mangled by high-entropy detection.
    path_sample = (
        "Edit /home/user/project/src/app.py and "
        "/var/lib/aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV/worker.py"
    )
    res_path = redact_text(path_sample)
    assert "/home/user/project/src/app.py" in res_path.redacted_text
    assert "/var/lib/aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV/worker.py" in res_path.redacted_text
    assert res_path.count == 0

    # Normal code with password identifiers must not be corrupted.
    code_sample = (
        "def login(user: str, password: str):\n"
        '    password = request.form["password"]\n'
        "    if password==None:\n"
        "        return False\n"
    )
    res_code = redact_text(code_sample)
    assert res_code.redacted_text == code_sample
    assert res_code.count == 0

    # New secret detectors: GitHub PAT, quoted password/passwd, anchored .env PASSWORD, PEM key.
    gh_pat = "ghp_" + ("aB1cD2eF3gH4" * 3)
    pem_block = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAK\n-----END RSA PRIVATE KEY-----"
    sample = (
        f"DB_PASSWORD=SuperSecret99\n"
        f"token={gh_pat} passwd='AnotherSecret' {pem_block}"
    )
    res = redact_text(sample)
    assert gh_pat not in res.redacted_text
    assert "SuperSecret99" not in res.redacted_text
    assert "AnotherSecret" not in res.redacted_text
    assert "MIIEowIBAAK" not in res.redacted_text
    assert REDACTED_API_KEY in res.redacted_text
    assert REDACTED_PASSWORD in res.redacted_text
    assert "passwd='[REDACTED_PASSWORD]'" in res.redacted_text
    assert "DB_PASSWORD=[REDACTED_PASSWORD]" in res.redacted_text
    assert REDACTED_PRIVATE_KEY in res.redacted_text
    assert {"API_KEY", "PASSWORD", "PRIVATE_KEY"}.issubset(set(res.tags))

    # tool_calls JSON arguments preserve numeric fields as valid JSON while redacting strings.
    import json

    messages = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "send_email",
                        "arguments": (
                            f'{{"order_id":4111111111111111,'
                            f'"to":"alice@example.com","token":"{gh_pat}"}}'
                        ),
                    },
                }
            ],
        }
    ]
    redacted, count, tags = _redact_messages(messages)
    fn_args = redacted[0]["tool_calls"][0]["function"]["arguments"]
    parsed_args = json.loads(fn_args)
    assert parsed_args["order_id"] == 4111111111111111
    assert isinstance(parsed_args["order_id"], int)
    assert "alice@example.com" not in fn_args
    assert gh_pat not in fn_args
    assert parsed_args["to"] == REDACTED_EMAIL
    assert parsed_args["token"] == REDACTED_API_KEY
    assert count == 2
    assert {"EMAIL", "API_KEY"}.issubset(set(tags))


def test_redactor_long_jwt_full_scan_and_email_boundary() -> None:
    # Long JWT segments (>512 / >1024 chars) must still be fully redacted.
    long_jwt = f"eyJ{'a' * 600}.eyJ{'b' * 1500}.{'c' * 700}"
    res_jwt = redact_text(f"token {long_jwt} end")
    assert long_jwt not in res_jwt.redacted_text
    assert REDACTED_JWT in res_jwt.redacted_text
    assert res_jwt.tags == ["JWT"]

    # Secret placed beyond the old 100 KB cap must be redacted (no unscanned tail).
    gh_pat = "ghp_" + ("xY9zW8vU7tS6" * 3)
    huge_text = ("safe filler text\n" * 7000) + f" leak={gh_pat}"
    assert len(huge_text) > 100_000
    res_huge = redact_text(huge_text)
    assert gh_pat not in res_huge.redacted_text
    assert REDACTED_API_KEY in res_huge.redacted_text

    # Repeated unclosed PEM headers must stay linear-time.
    start = time.perf_counter()
    res_pem = redact_text("-----BEGIN RSA PRIVATE KEY----- " * 5000)
    assert (time.perf_counter() - start) * 1000 < 200.0
    assert res_pem.count == 5000

    # Trailing sentence punctuation after an email is preserved; multi-part TLDs stay intact.
    res_email = redact_text("Contact alice@example.com. Or bob@example.com.au, thanks.")
    assert res_email.redacted_text == f"Contact {REDACTED_EMAIL}. Or {REDACTED_EMAIL}, thanks."
    assert res_email.count == 2


async def test_anonymous_sandbox_rate_limit_scoped_by_ip() -> None:
    seen_keys: list[str] = []

    async def _capture_eval(_script: str, _numkeys: int, key: str, *args: object) -> list[int]:
        seen_keys.append(key)
        return [1, 1, 0]

    redis_mock = AsyncMock()
    redis_mock.eval.side_effect = _capture_eval
    sandbox_auth = AuthContext(
        tenant_id=SANDBOX_TENANT_ID,
        key_id=None,
        rpm_limit=60,
        daily_budget_usd=5.0,
        is_sandbox=True,
    )
    await check_rate_limit(redis_mock, sandbox_auth, client_ip="203.0.113.5")
    await check_rate_limit(redis_mock, sandbox_auth, client_ip="198.51.100.7")
    assert seen_keys == [
        "bf:rl:ip:sandbox:203.0.113.5",
        "bf:rl:ip:sandbox:198.51.100.7",
    ]


async def test_effective_budget_cap_and_atomic_redis_reservation(
    db_session: AsyncSession,
) -> None:
    tenant = Tenant(name="Capped Co", daily_budget_usd=2.0)
    db_session.add(tenant)
    await db_session.flush()
    raw_key, key_prefix, key_hash = generate_virtual_key()
    db_session.add(
        ApiKey(
            tenant_id=tenant.id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            daily_budget_usd=10.0,  # exceeds tenant cap of 2.0
        )
    )
    await db_session.commit()

    auth = await authenticate_api_key(
        f"Bearer {raw_key}", session=db_session, sandbox_mode=False
    )
    # Effective cap must be min(tenant, key).
    assert auth.daily_budget_usd == pytest.approx(2.0)

    store: dict[str, float] = {}
    expiries: dict[str, int] = {}

    class _BudgetRedis:
        async def eval(self, script: str, _numkeys: int, key: str, *args: object) -> list:
            if "EXISTS" in script:
                delta = float(args[0])
                ttl = int(args[1])
                if key not in store:
                    return [0, "0"]
                updated = store[key] + delta
                if updated < 0:
                    store[key] = 0.0
                    expiries[key] = ttl
                    return [1, "0"]
                store[key] = updated
                expiries[key] = ttl
                return [1, str(updated)]
            # Reserve script
            db_spent = float(args[0])
            est = float(args[1])
            cap = float(args[2])
            ttl = int(args[3])
            if db_spent > 0 and key not in store:
                store[key] = db_spent
                expiries[key] = ttl
            current = store.get(key, 0.0)
            if current + est > cap + 1e-9:
                return [0, str(current)]
            updated = current + est
            store[key] = updated
            expiries[key] = ttl
            return [1, str(updated)]

    fake_redis = _BudgetRedis()
    now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
    key = f"bf:budget:{tenant.id}:2026-12-28"

    res = await reserve_daily_budget(
        fake_redis, auth, 1.25, db_spent_usd=0.50, snapshot_date="2026-12-28", now=now
    )
    assert res == ("2026-12-28", 1.25)
    assert store[key] == pytest.approx(1.75)
    assert expiries[key] == BUDGET_TTL_SECONDS

    # Second concurrent request exceeding 2.00 must raise 429 without modifying counter.
    with pytest.raises(HTTPException) as exc:
        await reserve_daily_budget(
            fake_redis, auth, 0.50, db_spent_usd=0.50, snapshot_date="2026-12-28", now=now
        )
    assert exc.value.status_code == 429
    assert store[key] == pytest.approx(1.75)

    # Reconcile actual spend (0.25) < reserved (1.25) -> releases 1.00 delta.
    await reconcile_daily_budget(fake_redis, tenant.id, "2026-12-28", 1.25, 0.25)
    assert store[key] == pytest.approx(0.75)

    # Reconcile on error/abort (actual = 0.0) releases full reservation.
    r2 = await reserve_daily_budget(fake_redis, auth, 0.50, now=now)
    assert r2 is not None
    assert store[key] == pytest.approx(1.25)
    await reconcile_daily_budget(fake_redis, tenant.id, r2[0], r2[1], 0.0)
    assert store[key] == pytest.approx(0.75)

    # Reconcile clamps at >= 0 and ignores missing keys (no bogus negative/partial counter).
    await reconcile_daily_budget(fake_redis, tenant.id, "2026-12-28", 5.00, 0.0)
    assert store[key] == pytest.approx(0.0)
    await reconcile_daily_budget(fake_redis, tenant.id, "2026-12-27", 1.00, 0.25)
    assert f"bf:budget:{tenant.id}:2026-12-27" not in store

    # UTC midnight boundary: snapshot_date != today re-reads DB spend for the new date.
    next_day = datetime(2026, 12, 29, 0, 0, 1, tzinfo=UTC)
    db_session.add(
        DailyUsage(
            tenant_id=tenant.id,
            date="2026-12-29",
            requests=1,
            cache_hits=0,
            tokens_saved=0,
            cost_saved_usd=0.0,
            cost_spent_usd=0.40,
        )
    )
    await db_session.commit()
    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    r_next = await reserve_daily_budget(
        fake_redis,
        auth,
        0.30,
        db_spent_usd=1.90,  # stale spend from 2026-12-28
        snapshot_date="2026-12-28",
        session_factory=session_factory,
        now=next_day,
    )
    assert r_next == ("2026-12-29", 0.30)
    assert store[f"bf:budget:{tenant.id}:2026-12-29"] == pytest.approx(0.70)

    # Redis unreachable fails open cleanly.
    down = AsyncMock()
    down.eval.side_effect = ConnectionError("redis down")
    assert await reserve_daily_budget(down, auth, 0.50, now=now) is None
    assert await reserve_daily_budget(None, auth, 0.50, now=now) is None


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        (
            "postgresql://user:pass@ep-demo.us-east-2.aws.neon.tech/neondb"
            "?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://user:pass@ep-demo.us-east-2.aws.neon.tech/neondb?ssl=require",
        ),
        (
            "postgres://user:pass@db.example.com:5432/bifrost",
            "postgresql+asyncpg://user:pass@db.example.com:5432/bifrost",
        ),
        (
            "postgresql+asyncpg://user:pass@db.example.com/bifrost"
            "?sslmode=verify-full&ssl=true&channel_binding=require",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=true",
        ),
        (
            "postgresql://user:pass@db.example.com/bifrost?sslmode=verify-full",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=verify-full",
        ),
        (
            "postgresql://user:pass@db.example.com/bifrost?sslmode=verify-ca",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=verify-ca",
        ),
        (
            "sqlite+aiosqlite:///./bifrost.db",
            "sqlite+aiosqlite:///./bifrost.db",
        ),
    ],
)
def test_database_url_normalization(raw_url: str, expected: str) -> None:
    cfg = Settings(_env_file=None, DATABASE_URL=raw_url)
    assert cfg.DATABASE_URL == expected

```

### docker-compose.yml
```yml
services:
  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
      args:
        INSTALL_DEV: "true"
    ports:
      - "127.0.0.1:8000:8000"
    volumes:
      - ./backend/app:/app/app
      - ./backend/tests:/app/tests:ro
      - model_cache:/app/.cache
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
      start_period: 60s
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
  model_cache:

```

### render.yaml
```yaml
services:
  - type: web
    name: bifrost-gateway
    runtime: docker
    plan: free
    dockerfilePath: ./backend/Dockerfile
    dockerContext: ./backend
    healthCheckPath: /health/live
    envVars:
      - key: ENV
        value: production
      - key: PRELOAD_MODELS
        value: "true"
      - key: SANDBOX_MODE
        value: "true"
      - key: LOG_LEVEL
        value: INFO
      - key: WEB_CONCURRENCY
        value: "1"
      - key: FASTEMBED_CACHE_PATH
        value: /app/.cache/fastembed
      - key: FASTEMBED_THREADS
        value: "2"
      - key: TIKTOKEN_CACHE_DIR
        value: /app/.cache/tiktoken
      - key: DATABASE_URL
        sync: false
      - key: REDIS_URL
        sync: false
      - key: CORS_ORIGINS
        sync: false
      - key: ADMIN_API_KEY
        generateValue: true
    buildFilter:
      paths:
        - backend/**
        - render.yaml
    autoDeploy: true

```

### .github/workflows/ci.yml
```yml
name: CI

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

jobs:
  backend:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: backend
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
          cache: pip
      - name: Install backend dependencies
        working-directory: .
        run: pip install "./backend[dev]"
      - name: Lint with ruff
        run: ruff check .
      - name: Run pytest
        env:
          BIFROST_TEST_EMBEDDER: "1"
        run: pytest -v

  frontend:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: frontend
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-node@v7
        with:
          node-version: "24"
          cache: npm
          cache-dependency-path: frontend/package-lock.json
      - name: Install frontend dependencies
        run: npm ci
      - name: Build frontend
        run: npm run build

```

### README.md
```md
# Bifrost v2

OpenAI-compatible LLM gateway that cuts API spend and protects sensitive prompts through PII/secret redaction, 2-tier semantic caching, deterministic token compression, and an L2-regularized ONNX logistic fast/frontier router — with a real-time React observability dashboard and SSE playground.

```mermaid
flowchart LR
    Client["OpenAI SDK / App"] --> Guard["1. Guard & Auth<br/>SHA-256 key · RPM · Budget · 2MB cap"]
    Guard --> Redact["2. PII Redactor<br/>API keys · JWT · Email · Phone · Card"]
    Redact --> Cache{"3. 2-Tier Cache<br/>L1 Redis · L2 Cosine"}
    Cache -- "Hit (L1/L2)" --> Resp["Response / SSE Replay<br/>+ X-Bifrost-* Headers"]
    Cache -- Miss --> Compress["4. Safe Compressor<br/>Preserves code · JSON · URLs"]
    Compress --> Route["5. ONNX Router<br/>bge-small + 6 struct features"]
    Route --> Upstream["6. Circuit-Broken Upstream<br/>Sandbox or Live BYOK (HTTP/2 SSE)"]
    Upstream --> Resp
    Upstream -. "Async telemetry & cache write" .-> Store[("Postgres + Redis")]
```

## Engineering Highlights

- **SSRF Protection with DNS Pinning:** Custom `X-Upstream-URL` targets enforce `http`/`https` only, resolve DNS asynchronously, reject non-global IPs (`not ip.is_global` — blocking loopback, RFC 1918, link-local/metadata, and CGNAT `100.64.0.0/10`), and pin the validated IP at connect time over HTTP/1.1 to close the DNS TOCTOU gap without breaking HTTP/2 `:authority`.
- **Zero-Storage BYOK & SHA-256 Virtual Keys:** `X-Provider-Key` headers stay in memory only and are scrubbed from `structlog` processors. Virtual `bf_live_*` keys store only SHA-256 digests (`key_hash`) with prefix indexing, soft revocation, per-key RPM sliding windows in Redis (fail-open on Redis outage), and daily USD budget caps.
- **Strict Tenant & Workspace Isolation:** Every cache key scopes on `(tenant_id, mode, upstream_host, model_requested, profile, system_prompt_hash, sampling_params)`. Anonymous sandbox mode is **read-only** for keys and omits prompt previews on trace reads, with RPM rate limits scoped per client IP; self-serve **Private Workspaces** (`POST /api/workspaces`, IP rate-limited at 5/min) provision isolated `bf_live_*` tenants with private traces, metrics, and keys in Postgres.
- **Bounded-Memory ML Stack:** Runs a single Uvicorn worker (`WEB_CONCURRENCY=1`), `fastembed` `BAAI/bge-small-en-v1.5` (`threads=2`) off the event loop via `asyncio.to_thread`, a `~5.5 KB` (5,466 bytes) ONNX logistic router (`router.onnx`), and a global L2 in-memory ring buffer capped at 1,000 entries with LRU eviction plus Redis `MGET` hydration (peak container RSS has not yet been benchmarked via `docker stats`).
- **True Zero-Buffer SSE & Half-Open Circuit Breakers:** Per-provider breakers (`CLOSED` → `OPEN` after 5 consecutive 5xx/timeout failures → `HALF_OPEN` after 30s) release probes cleanly on client disconnect (`CancelledError` / `GeneratorExit`) and skip cache writes on incomplete streams.
- **OWASP Hardening:** Pure ASGI security-headers middleware (`nosniff`, `DENY`, `strict-origin-when-cross-origin`, `Permissions-Policy`, strict API CSP), explicit CORS allowlists, `--no-server-header` on Uvicorn, and 2 MB body size cap (`413`).

## Benchmark Results

Measured against the running Docker Compose stack (`http://backend:8000`) with `python backend/benchmarks/run_benchmark.py --url http://backend:8000` (100 deterministic requests: 18 simple QA, 16 complex reasoning/design, 16 verbose boilerplate prompts, 20 exact repeats, 18 close paraphrases, and 12 prompts with synthetic PII/secret fixtures). Raw aggregate output is stored in [results.json](backend/benchmarks/results.json).

| Metric | Result |
| :--- | :--- |
| Profile / Baseline / Embedder | `balanced` / `gpt-4o` / `fastembed` (`BAAI/bge-small-en-v1.5`), sandbox mode |
| L1 Exact Cache Hits | **20** (**20.0%** overall, **100.0%** repeat recall) |
| L2 Semantic Cache Hits | **16** (**16.0%** overall, **88.9%** paraphrase recall) |
| Total Cache Hit Rate | **36.0%** (64 misses) |
| Routing Split (on 64 misses) | **27** Fast (**42.2%**) / **37** Frontier (**57.8%**), **2** escalated via confidence band |
| Input Token Reduction | **1,149 / 4,316** (**26.6%**) — **combined cache hits + compression** |
| Simulated Cost Reduction | **\$0.030728** saved (**\$0.024882** vs. **\$0.055610** baseline, **55.3%**) |
| Gateway Overhead (P50 / P95 / P99) | **13.72 ms** / **48.36 ms** / **59.42 ms** |
| Synthetic PII Redaction Recall | **12/12 (100.0%)** on injected test fixtures |

### Methodology & Limitations

- **Synthetic workload:** Cache hit rates and savings reflect a fixed 100-request mixed workload that intentionally includes 20 exact repeats and 18 paraphrases; real production traffic distribution will vary substantially.
- **Combined token reduction:** `X-Bifrost-Tokens-Saved` counts full `tokens_in_orig` avoided on L1/L2 cache hits **plus** prompt tokens trimmed by the compressor on cache misses, so the **26.6%** (`1,149 / 4,316`) figure reflects both stages together rather than compression alone.
- **Simulated pricing:** Cost reduction compares served tier/cache pricing against an unrouted `gpt-4o` baseline in the pricing registry during sandbox mode — no live LLM provider API calls or spend occurred.
- **Local latency:** Overhead timings (P50/P95/P99) were measured over local Docker Compose networking (`http://backend:8000`) with Postgres 16 and Redis 7 on the same host; WAN/managed-cloud DB and Redis round-trips will add latency.
- **Redaction scope:** PII recall (`12/12`) covers only the 12 injected synthetic test fixtures (API keys, JWT, email, phone, Luhn-valid card); false-positive precision on benign text is not benchmarked.

### ONNX Complexity Router (`router_meta.json`)

Trained via [train_router.py](backend/ml/train_router.py) on **624 balanced prompts** across **304 unique source groups** (312 `fast` / 312 `frontier`, including 144 ambiguous boundary prompts) using `BAAI/bge-small-en-v1.5` (384-d, unscaled unit-norm) + 6 standardized structural features (390-d total) with an **L2-regularized ONNX logistic router** (`LogisticRegression(C=0.25)`; Brier score reported; **no post-hoc calibrator fitted**). All template variants of a source item stay in the same group using `GroupShuffleSplit(80/20)` and 5-fold `StratifiedGroupKFold` so train/test and CV splits have zero template leakage. Artifact: [router.onnx](backend/app/ml/router.onnx) (**5,466 bytes / ~5.5 KB**, ORT max abs diff `1.79e-07`, rounded `1.8e-07` in `router_meta.json`).

| Model (same grouped split: 493 train / 131 test) | 5-Fold Group CV F1 | Test Acc | Precision | Recall | F1 | ROC-AUC | Brier | Size |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L2-regularized ONNX logistic router | 0.9168 ± 0.0266 | 0.9313 | 0.9577 | 0.9189 | 0.9379 | 0.9877 | 0.0491 | ~5.5 KB |
| Rule-based structural baseline\* | — | 0.9084 | 0.9697 | 0.8649 | 0.9143 | — | — | 0 B |

\*Rule-based baseline predicts `frontier` when `has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 or norm_token_count >= 0.06`. On the same 131-sample grouped test split (`57` fast / `74` frontier), adding `bge-small` embeddings + L2 logistic regression improves accuracy by `+0.0229`, recall by `+0.0540`, and F1 by `+0.0236` over the rule-based baseline.

- **Probability quantiles (held-out grouped test):** `min=0.037`, `p25=0.151`, `p50=0.716`, `p75=0.982`, `max=1.000`.
- **Profile thresholds:** `quality=0.25`, `balanced=0.50`, `eco=0.72`, `aggressive=0.80` (with a `0.08` low-confidence escalation band and automatic escalation when `tools` or legacy `functions` are present).
- These metrics reflect a curated synthetic prompt dataset rather than production traffic guarantees.

## Quickstart

```bash
# 1. Start backend, Postgres 16, and Redis 7
docker compose up -d --build

# 2. Configure and start the React dashboard
cd frontend && cp .env.example .env && npm install && npm run dev
```

Open `http://localhost:5173` for the dashboard, or point any OpenAI SDK client straight at `http://localhost:8000/v1`:

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="bf_sandbox")
resp = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "What is the capital of France?"}],
    extra_headers={"X-Bifrost-Profile": "balanced"},
)
```

For Live BYOK mode, pass your own provider key via `extra_headers={"X-Provider-Key": "<key>"}` (optionally with `X-Upstream-URL`). Every response returns telemetry headers: `X-Bifrost-Trace-Id`, `X-Bifrost-Mode`, `X-Bifrost-Cache`, `X-Bifrost-Similarity`, `X-Bifrost-Model-Served`, `X-Bifrost-Tokens-Saved`, `X-Bifrost-Cost-Saved-Usd`, `X-Bifrost-Overhead-Ms`, `X-Bifrost-Redactions`, `X-Bifrost-Complexity-Score`, and `X-Bifrost-Escalated`.

## Repository Layout

- `backend/` — FastAPI gateway, pipeline (`guard`, `redactor`, `embedder`, `cache`, `compressor`, `router`, `upstream`, `telemetry`), SQLAlchemy models, ONNX training script (`ml/`), benchmark (`benchmarks/`), and 68+ pytest tests.
- `frontend/` — React 18 + TypeScript + Vite + Tailwind + `motion/react` + Recharts observability console (`Overview`, `Playground`, `Traces`, `Virtual Keys`).
- `render.yaml` — Render Docker Blueprint for the backend service.
- `docker-compose.yml` — Local multi-service stack (`backend`, `postgres:16-alpine`, `redis:7-alpine`).

## Deployment (Render + Upstash + Neon + Cloudflare Pages)

1. **Database & Cache:** Create a Postgres database (Neon or Supabase) using the `postgresql+asyncpg://...` connection string, and a Redis instance (Upstash) using `rediss://...`.
2. **Backend (Render):** Connect this repo using [render.yaml](render.yaml). It builds `backend/Dockerfile` with `PRELOAD_MODELS=true` (pre-warming `BAAI/bge-small-en-v1.5`, `o200k_base`, and `cl100k_base` into `/app/.cache`), pins `WEB_CONCURRENCY=1`, and checks `/health/live` (supports `GET` and `HEAD`). Set `DATABASE_URL`, `REDIS_URL`, and `CORS_ORIGINS` (e.g., `["https://your-app.pages.dev"]`). `ADMIN_API_KEY` auto-generates.
3. **Frontend (Cloudflare Pages):** Point to `frontend/`, build command `npm run build`, output directory `dist`, and set `VITE_API_BASE_URL` to your Render service URL. Security headers are included automatically via [frontend/public/_headers](frontend/public/_headers).

## Verification

```bash
docker compose exec -T backend pytest
docker compose exec -T backend ruff check .
cd frontend && npm run build
```

```

### LICENSE
```
MIT License

Copyright (c) 2026 H Sidhartha Kedlaya

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

