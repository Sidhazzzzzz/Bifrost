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
    key_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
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
