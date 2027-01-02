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

    # Normal code with password identifiers and env indirections must not be corrupted.
    code_sample = (
        "def login(user: str, password: str):\n"
        '    password = request.form["password"]\n'
        "    if password==None:\n"
        "        return False\n"
        'PASSWORD=os.getenv("DB_PASSWORD")\n'
    )
    res_code = redact_text(code_sample)
    assert res_code.redacted_text == code_sample
    assert res_code.count == 0

    # New secret detectors: GitHub PAT, quoted password/passwd, anchored .env PASSWORD, PEM key.
    gh_pat = "ghp_" + ("aB1cD2eF3gH4" * 3)
    pem_block = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAK\n-----END RSA PRIVATE KEY-----"
    sample = (
        f"DB_PASSWORD=SuperSecret99\n"
        f"export DB_PASSWORD=hunter2hunter2\n"
        f'password = "it\'s-secret-99"\n'
        f"token={gh_pat} passwd='AnotherSecret' {pem_block}"
    )
    res = redact_text(sample)
    assert gh_pat not in res.redacted_text
    assert "SuperSecret99" not in res.redacted_text
    assert "hunter2hunter2" not in res.redacted_text
    assert "it's-secret-99" not in res.redacted_text
    assert "AnotherSecret" not in res.redacted_text
    assert "MIIEowIBAAK" not in res.redacted_text
    assert REDACTED_API_KEY in res.redacted_text
    assert REDACTED_PASSWORD in res.redacted_text
    assert "passwd='[REDACTED_PASSWORD]'" in res.redacted_text
    assert 'password = "[REDACTED_PASSWORD]"' in res.redacted_text
    assert "export DB_PASSWORD=[REDACTED_PASSWORD]" in res.redacted_text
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


def test_redact_json_strings_secret_keys_and_depth_cap() -> None:
    import json

    from app.routes.proxy import _redact_json_strings

    payload = {
        "password": "hunter2hunter2",
        "client_secret": "abcdefghij1234567890",
        "order_id": 4111111111111111,
    }
    clean, count, tags = _redact_json_strings(payload)
    assert clean["password"] == "[REDACTED_SECRET]"
    assert clean["client_secret"] == "[REDACTED_SECRET]"
    assert clean["order_id"] == 4111111111111111
    assert isinstance(clean["order_id"], int)
    assert count == 2
    assert "SECRET" in tags

    # Valid JSON round-trip via _redact_messages preserves integer type.
    msgs = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "tc_secret",
                    "type": "function",
                    "function": {"name": "auth", "arguments": json.dumps(payload)},
                }
            ],
        }
    ]
    redacted_msgs, msg_count, msg_tags = _redact_messages(msgs)
    parsed = json.loads(redacted_msgs[0]["tool_calls"][0]["function"]["arguments"])
    assert parsed == {
        "password": "[REDACTED_SECRET]",
        "client_secret": "[REDACTED_SECRET]",
        "order_id": 4111111111111111,
    }
    assert isinstance(parsed["order_id"], int)
    assert msg_count == 2
    assert "SECRET" in msg_tags

    # Deeply nested JSON (100 levels) must not raise RecursionError or leak values past depth 32.
    nested: dict[str, object] = {"leaf": "ok"}
    for _ in range(100):
        nested = {"a": nested}
    out_nested, nested_count, nested_tags = _redact_json_strings(nested)
    assert isinstance(out_nested, dict)
    assert nested_count == 1
    assert "SECRET" in nested_tags


async def test_legacy_api_keys_role_migration_promotes_oldest_active(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_schema.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    engine = create_engine(db_url)
    raw_old, prefix_old, hash_old = generate_virtual_key()
    raw_new, prefix_new, hash_new = generate_virtual_key()

    # Simulate an existing DB created before ApiKey.role existed.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE tenants ("
                "id VARCHAR(64) PRIMARY KEY, "
                "name VARCHAR(128) NOT NULL, "
                "daily_budget_usd FLOAT NOT NULL DEFAULT 5.0, "
                "created_at DATETIME NOT NULL)"
            )
        )
        await conn.execute(
            text(
                "CREATE TABLE api_keys ("
                "id VARCHAR(64) PRIMARY KEY, "
                "tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
                "key_prefix VARCHAR(32) NOT NULL, "
                "key_hash VARCHAR(64) NOT NULL UNIQUE, "
                "rpm_limit INTEGER NOT NULL DEFAULT 60, "
                "daily_budget_usd FLOAT NOT NULL DEFAULT 5.0, "
                "revoked_at DATETIME, "
                "created_at DATETIME NOT NULL)"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, daily_budget_usd, created_at) "
                "VALUES ('t-legacy', 'Legacy Co', 5.0, '2026-01-01 00:00:00')"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO api_keys "
                "(id, tenant_id, key_prefix, key_hash, rpm_limit, daily_budget_usd, created_at) "
                "VALUES (:id, 't-legacy', :prefix, :hash, 60, 5.0, :created_at)"
            ),
            [
                {
                    "id": "key-older",
                    "prefix": prefix_old,
                    "hash": hash_old,
                    "created_at": "2026-01-01 01:00:00",
                },
                {
                    "id": "key-newer",
                    "prefix": prefix_new,
                    "hash": hash_new,
                    "created_at": "2026-01-02 01:00:00",
                },
            ],
        )

    await init_db(engine, sandbox_mode=True)
    await engine.dispose()

    # Boot app against migrated DB and confirm GET /api/keys returns 200 with roles populated.
    cfg = Settings(_env_file=None, ENV="test", DATABASE_URL=db_url, SANDBOX_MODE=True)
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            resp = await client.get(
                "/api/keys",
                headers={"Authorization": f"Bearer {raw_old}"},
            )
            assert resp.status_code == 200
            by_id = {row["id"]: row["role"] for row in resp.json()}
            assert by_id == {"key-older": "owner", "key-newer": "member"}

            # Confirm the newer member key cannot mint keys while the promoted owner can.
            assert (
                await client.post(
                    "/api/keys",
                    json={"rpm_limit": 10, "daily_budget_usd": 1.0},
                    headers={"Authorization": f"Bearer {raw_new}"},
                )
            ).status_code == 403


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
            "postgresql://user:pass@db.example.com/bifrost?sslmode=prefer",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=prefer",
        ),
        (
            "postgresql://user:pass@db.example.com/bifrost?sslmode=allow",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=allow",
        ),
        (
            "postgresql://user:pass@db.example.com/bifrost?sslmode=disable",
            "postgresql+asyncpg://user:pass@db.example.com/bifrost?ssl=disable",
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


def test_asyncpg_verify_ssl_uses_system_ca_context() -> None:
    import ssl

    from app.db.session import _asyncpg_ssl_connect_args

    full_args = _asyncpg_ssl_connect_args(
        "postgresql+asyncpg://u:p@ep-demo.neon.tech/neondb?ssl=verify-full"
    )
    assert isinstance(full_args["ssl"], ssl.SSLContext)
    assert full_args["ssl"].check_hostname is True
    assert full_args["ssl"].verify_mode == ssl.CERT_REQUIRED

    ca_args = _asyncpg_ssl_connect_args(
        "postgresql+asyncpg://u:p@ep-demo.neon.tech/neondb?ssl=verify-ca"
    )
    assert isinstance(ca_args["ssl"], ssl.SSLContext)
    assert ca_args["ssl"].check_hostname is False
    assert ca_args["ssl"].verify_mode == ssl.CERT_REQUIRED

    assert (
        _asyncpg_ssl_connect_args(
            "postgresql+asyncpg://u:p@ep-demo.neon.tech/neondb?ssl=require"
        )
        == {}
    )


@pytest.mark.parametrize(
    ("raw_origins", "expected"),
    [
        (
            " https://bifrost.pages.dev/ , http://localhost:5173/ , ",
            ["https://bifrost.pages.dev", "http://localhost:5173"],
        ),
        (
            '["https://bifrost.pages.dev/", " http://localhost:5173 "]',
            ["https://bifrost.pages.dev", "http://localhost:5173"],
        ),
        (
            ["https://bifrost.pages.dev///", ""],
            ["https://bifrost.pages.dev"],
        ),
    ],
)
def test_cors_origins_trims_whitespace_and_slashes(
    raw_origins: object, expected: list[str]
) -> None:
    cfg = Settings(_env_file=None, CORS_ORIGINS=raw_origins)  # type: ignore[arg-type]
    assert cfg.CORS_ORIGINS == expected
