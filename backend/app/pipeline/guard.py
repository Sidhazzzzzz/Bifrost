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
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.db.models import ApiKey, DailyUsage, RequestLog, Tenant, hash_api_key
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
    tenant_daily_budget_usd: float | None = None


@dataclass(frozen=True)
class ControlPlaneAuth:
    tenant_id: str
    key_id: str | None = None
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
    tenant_budget = tenant.daily_budget_usd if tenant is not None else api_key.daily_budget_usd
    effective_budget = min(tenant_budget, api_key.daily_budget_usd)

    return AuthContext(
        tenant_id=api_key.tenant_id,
        key_id=api_key.id,
        rpm_limit=api_key.rpm_limit,
        daily_budget_usd=effective_budget,
        is_sandbox=False,
        role=api_key.role,
        tenant_daily_budget_usd=tenant_budget,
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
            key_id=auth.key_id,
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


async def get_daily_key_spent_usd(
    session: AsyncSession,
    tenant_id: str,
    key_id: str,
    date_str: str,
) -> float:
    """Sum persisted RequestLog spend for a single virtual API key on a UTC date."""
    day_start = datetime.fromisoformat(date_str).replace(tzinfo=UTC)
    day_end = day_start + timedelta(days=1)
    total = (
        await session.execute(
            select(func.coalesce(func.sum(RequestLog.cost_actual_usd), 0.0)).where(
                RequestLog.tenant_id == tenant_id,
                RequestLog.key_id == key_id,
                RequestLog.created_at >= day_start,
                RequestLog.created_at < day_end,
            )
        )
    ).scalar_one()
    return float(total or 0.0)


async def check_daily_budget(
    session: AsyncSession,
    auth: AuthContext,
    *,
    now: datetime | None = None,
) -> tuple[float, str]:
    """Reject requests with 429 when tenant or per-key daily spend has reached the budget cap.

    Returns (db_spent_usd, snapshot_date) so Redis reservations seed the matching UTC day.
    """
    current = now or datetime.now(UTC)
    today = current.date().isoformat()
    # Sandbox uses mock responses and stays RPM-limited so simulated spend never locks the demo.
    if auth.is_sandbox:
        return 0.0, today
    usage = await session.get(DailyUsage, (auth.tenant_id, today))
    tenant_spent = float(usage.cost_spent_usd) if usage is not None else 0.0
    tenant_cap = (
        auth.tenant_daily_budget_usd
        if auth.tenant_daily_budget_usd is not None
        else auth.daily_budget_usd
    )
    if tenant_spent >= tenant_cap:
        raise HTTPException(
            status_code=429,
            detail=f"Daily budget limit of ${tenant_cap:.2f} USD exceeded",
            headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
        )
    if auth.key_id:
        key_spent = await get_daily_key_spent_usd(session, auth.tenant_id, auth.key_id, today)
        if key_spent >= auth.daily_budget_usd:
            raise HTTPException(
                status_code=429,
                detail=f"Daily key budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
                headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
            )
    return tenant_spent, today


async def reserve_daily_budget(
    redis_client: redis.Redis | None,
    auth: AuthContext,
    estimated_cost_usd: float,
    *,
    db_spent_usd: float = 0.0,
    key_db_spent_usd: float = 0.0,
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
    seed_key_spent = key_db_spent_usd
    tenant_cap = (
        auth.tenant_daily_budget_usd
        if auth.tenant_daily_budget_usd is not None
        else auth.daily_budget_usd
    )
    if snapshot_date is not None and snapshot_date != today:
        if session_factory is not None:
            async with session_factory() as session:
                usage = await session.get(DailyUsage, (auth.tenant_id, today))
                seed_spent = float(usage.cost_spent_usd) if usage is not None else 0.0
                if auth.key_id:
                    seed_key_spent = await get_daily_key_spent_usd(
                        session, auth.tenant_id, auth.key_id, today
                    )
        else:
            seed_spent = 0.0
            seed_key_spent = 0.0
        if seed_spent >= tenant_cap:
            raise HTTPException(
                status_code=429,
                detail=f"Daily budget limit of ${tenant_cap:.2f} USD exceeded",
                headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
            )
        if auth.key_id and seed_key_spent >= auth.daily_budget_usd:
            raise HTTPException(
                status_code=429,
                detail=f"Daily key budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
                headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
            )

    tenant_key = f"bf:budget:{auth.tenant_id}:{today}"
    try:
        res = await redis_client.eval(
            _RESERVE_BUDGET_LUA,
            1,
            tenant_key,
            f"{seed_spent:.8f}",
            f"{estimated_cost_usd:.8f}",
            f"{tenant_cap:.8f}",
            BUDGET_TTL_SECONDS,
        )
        allowed = int(res[0])
    except Exception as exc:
        logger.warning("budget_reserve_fail_open", tenant_id=auth.tenant_id, error=str(exc))
        return None

    if allowed == 0:
        raise HTTPException(
            status_code=429,
            detail=f"Daily budget limit of ${tenant_cap:.2f} USD exceeded",
            headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
        )

    if auth.key_id:
        key_bucket = f"bf:budget:key:{auth.key_id}:{today}"
        try:
            key_res = await redis_client.eval(
                _RESERVE_BUDGET_LUA,
                1,
                key_bucket,
                f"{seed_key_spent:.8f}",
                f"{estimated_cost_usd:.8f}",
                f"{auth.daily_budget_usd:.8f}",
                BUDGET_TTL_SECONDS,
            )
            key_allowed = int(key_res[0])
        except Exception as exc:
            logger.warning(
                "budget_key_reserve_fail_open",
                tenant_id=auth.tenant_id,
                key_id=auth.key_id,
                error=str(exc),
            )
            return today, estimated_cost_usd
        if key_allowed == 0:
            # Roll back tenant reservation when per-key cap rejects the request.
            try:
                await redis_client.eval(
                    _RECONCILE_BUDGET_LUA,
                    1,
                    tenant_key,
                    f"{-estimated_cost_usd:.8f}",
                    BUDGET_TTL_SECONDS,
                )
            except Exception as exc:
                logger.warning("budget_rollback_failed", tenant_id=auth.tenant_id, error=str(exc))
            raise HTTPException(
                status_code=429,
                detail=f"Daily key budget limit of ${auth.daily_budget_usd:.2f} USD exceeded",
                headers={"Retry-After": str(_seconds_until_next_utc_day(current))},
            )

    return today, estimated_cost_usd


async def reconcile_daily_budget(
    redis_client: redis.Redis | None,
    tenant_id: str,
    date_str: str,
    reserved_usd: float,
    actual_usd: float,
    *,
    key_id: str | None = None,
) -> None:
    """Reconcile Redis budget reservation with (actual - reserved); fail open on error."""
    if redis_client is None or not date_str:
        return
    delta = round(actual_usd - reserved_usd, 8)
    if delta == 0.0:
        return
    tenant_key = f"bf:budget:{tenant_id}:{date_str}"
    try:
        await redis_client.eval(
            _RECONCILE_BUDGET_LUA,
            1,
            tenant_key,
            f"{delta:.8f}",
            BUDGET_TTL_SECONDS,
        )
    except Exception as exc:
        logger.warning("budget_reconcile_failed", tenant_id=tenant_id, error=str(exc))
    if key_id:
        key_bucket = f"bf:budget:key:{key_id}:{date_str}"
        try:
            await redis_client.eval(
                _RECONCILE_BUDGET_LUA,
                1,
                key_bucket,
                f"{delta:.8f}",
                BUDGET_TTL_SECONDS,
            )
        except Exception as exc:
            logger.warning(
                "budget_key_reconcile_failed",
                tenant_id=tenant_id,
                key_id=key_id,
                error=str(exc),
            )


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

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Upstream URL must not contain embedded credentials")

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
