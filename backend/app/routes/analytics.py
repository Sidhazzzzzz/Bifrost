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
        if (
            cp_auth.role == "member"
            and not cp_auth.is_admin
            and not cp_auth.is_anonymous_sandbox
        ):
            conditions.append(RequestLog.key_id == cp_auth.key_id)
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
        conditions = [
            RequestLog.trace_id == trace_id,
            RequestLog.tenant_id == tenant_id,
        ]
        if (
            cp_auth.role == "member"
            and not cp_auth.is_admin
            and not cp_auth.is_anonymous_sandbox
        ):
            conditions.append(RequestLog.key_id == cp_auth.key_id)
        row = (
            await session.execute(select(RequestLog).where(*conditions))
        ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return _serialize_trace(row, include_diff_payload=not hide_previews)
