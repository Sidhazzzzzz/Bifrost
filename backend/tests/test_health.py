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
