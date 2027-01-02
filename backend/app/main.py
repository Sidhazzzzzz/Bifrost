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
_HSTS_HEADER = (
    b"strict-transport-security",
    b"max-age=31536000; includeSubDomains",
)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware applying OWASP security headers without buffering streams."""

    def __init__(self, app: ASGIApp, *, is_production: bool = False) -> None:
        self.app = app
        self.is_production = is_production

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
                if self.is_production and _HSTS_HEADER[0] not in existing:
                    raw_headers.append(_HSTS_HEADER)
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

    is_production = cfg.ENV.strip().lower() == "production"
    app = FastAPI(
        title="Bifrost v2",
        version="2.0.0",
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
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
    app.add_middleware(SecurityHeadersMiddleware, is_production=is_production)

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
