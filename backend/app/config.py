import json
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENV: str = "development"
    DATABASE_URL: str = "sqlite+aiosqlite:///./bifrost.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    SANDBOX_MODE: bool = True
    TRUST_CF_HEADERS: bool = False
    ADMIN_API_KEY: str = ""
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        raw = value.strip()
        if not raw:
            return raw

        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
            return raw
        if scheme in {"postgres", "postgresql"}:
            scheme = "postgresql+asyncpg"

        if parts.query:
            params = parse_qsl(parts.query, keep_blank_values=True)
            has_ssl = any(k.lower() == "ssl" for k, _ in params)
            cleaned: list[tuple[str, str]] = []
            for key, val in params:
                low = key.lower()
                if low == "channel_binding":
                    continue
                if low == "sslmode" and val.lower() in {
                    "disable",
                    "allow",
                    "prefer",
                    "require",
                    "verify-full",
                    "verify-ca",
                }:
                    if not has_ssl:
                        cleaned.append(("ssl", val.lower()))
                        has_ssl = True
                    continue
                cleaned.append((key, val))
            query = urlencode(cleaned)
        else:
            query = parts.query

        return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        items: list[object]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                items = parsed if isinstance(parsed, list) else []
            else:
                items = stripped.split(",")
        elif isinstance(value, (list, tuple, set)):
            items = list(value)
        else:
            return value
        normalized = [
            origin.strip().rstrip("/")
            for origin in items
            if isinstance(origin, str) and origin.strip().rstrip("/")
        ]
        if "*" in normalized:
            raise ValueError(
                "Wildcard '*' is not allowed in CORS_ORIGINS when credentials are enabled"
            )
        return normalized
