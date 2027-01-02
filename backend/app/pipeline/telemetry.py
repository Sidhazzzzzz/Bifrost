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
    key_id: str | None = None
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
                    key_id=record.key_id,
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
