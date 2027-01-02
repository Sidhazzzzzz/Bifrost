import ssl
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import event, inspect, text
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


def _asyncpg_ssl_connect_args(database_url: str) -> dict[str, object]:
    """Use system CAs for ssl=verify-full/verify-ca so slim images don't need root.crt."""
    parts = urlsplit(database_url)
    if parts.scheme.lower() != "postgresql+asyncpg" or not parts.query:
        return {}
    ssl_mode = next(
        (v.lower() for k, v in parse_qsl(parts.query) if k.lower() == "ssl"),
        "",
    )
    if ssl_mode not in {"verify-full", "verify-ca"}:
        return {}
    ctx = ssl.create_default_context()
    if ssl_mode == "verify-ca":
        ctx.check_hostname = False
    return {"ssl": ctx}


def create_engine(database_url: str) -> AsyncEngine:
    connect_args = _asyncpg_ssl_connect_args(database_url)
    engine = create_async_engine(database_url, pool_pre_ping=True, connect_args=connect_args)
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


def _migrate_api_keys_role(sync_conn: object) -> None:
    inspector = inspect(sync_conn)  # type: ignore[arg-type]
    if not inspector.has_table("api_keys"):
        return
    cols = {col["name"] for col in inspector.get_columns("api_keys")}
    if "role" in cols:
        return
    sync_conn.execute(  # type: ignore[attr-defined]
        text("ALTER TABLE api_keys ADD COLUMN role VARCHAR(16) NOT NULL DEFAULT 'member'")
    )
    sync_conn.execute(  # type: ignore[attr-defined]
        text(
            "UPDATE api_keys SET role = 'owner' "
            "WHERE id IN ("
            "  SELECT id FROM ("
            "    SELECT id, ROW_NUMBER() OVER ("
            "      PARTITION BY tenant_id ORDER BY created_at ASC, id ASC"
            "    ) AS rn "
            "    FROM api_keys "
            "    WHERE revoked_at IS NULL"
            "  ) sub WHERE rn = 1"
            ")"
        )
    )


def _migrate_request_logs_key_id(sync_conn: object) -> None:
    inspector = inspect(sync_conn)  # type: ignore[arg-type]
    if not inspector.has_table("request_logs"):
        return
    cols = {col["name"] for col in inspector.get_columns("request_logs")}
    if "key_id" in cols:
        return
    sync_conn.execute(  # type: ignore[attr-defined]
        text("ALTER TABLE request_logs ADD COLUMN key_id VARCHAR(64)")
    )
    sync_conn.execute(  # type: ignore[attr-defined]
        text(
            "CREATE INDEX IF NOT EXISTS ix_request_logs_key_id "
            "ON request_logs (key_id)"
        )
    )


async def init_db(engine: AsyncEngine, *, sandbox_mode: bool = False) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_migrate_api_keys_role)
        await conn.run_sync(_migrate_request_logs_key_id)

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
