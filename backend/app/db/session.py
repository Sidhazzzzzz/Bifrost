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
