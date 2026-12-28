import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.db.models import ApiKey, Tenant, generate_virtual_key
from app.pipeline.guard import check_ip_rate_limit, resolve_control_plane_tenant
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
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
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
        tenant_id = await resolve_control_plane_tenant(request, authorization, session)
        if await session.get(Tenant, tenant_id) is None:
            raise HTTPException(status_code=404, detail="Tenant not found")
        raw_key, key_prefix, key_hash = generate_virtual_key()
        api_key = ApiKey(
            tenant_id=tenant_id,
            key_prefix=key_prefix,
            key_hash=key_hash,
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
        tenant_id = await resolve_control_plane_tenant(request, authorization, session)
        api_key = (
            await session.execute(
                select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if api_key is None:
            raise HTTPException(status_code=404, detail="API key not found")
        if api_key.revoked_at is None:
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
