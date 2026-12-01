from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ADMIN_PORT = 8000
INGESTION_PORT = 8001


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TELEMETRY_", extra="ignore", hide_input_in_errors=True
    )

    sqlite_path: Path = Path("telemetry.sqlite3")
    admin_username: str = "admin"
    admin_password: str = Field(default="", repr=False)
    allow_http_admin: bool = False
    admin_origin: str = "http://localhost:8080"
    behind_proxy: bool = False
    session_hours: Annotated[int, Field(ge=1, le=168)] = 12

    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    writer_password: str = Field(default="", repr=False)
    activity_password: str = Field(default="", repr=False)
    retention_days: Annotated[int, Field(ge=1, le=3650)] = 90
    http_timeout: Annotated[float, Field(ge=1, le=30)] = 5

    ingestion_url: str = "http://localhost:8081/v1/events"
    grafana_url: str = "http://localhost:3000"
    grafana_health_url: str = "http://grafana:3000/api/health"
    mcp_url: str = ""
    mcp_health_url: str = "http://mcp:8000/health"

    max_body_bytes: Annotated[int, Field(ge=1024, le=8_388_608)] = 1_048_576
    max_event_bytes: Annotated[int, Field(ge=256, le=524_288)] = 32_768
    max_batch_events: Annotated[int, Field(ge=1, le=2000)] = 250
    max_property_depth: Annotated[int, Field(ge=1, le=40)] = 12
    max_property_nodes: Annotated[int, Field(ge=1, le=10_000)] = 1000
    max_ingest_concurrency: Annotated[int, Field(ge=1, le=64)] = 8
    body_timeout: Annotated[float, Field(ge=1, le=60)] = 10

    login_rate: Annotated[int, Field(ge=1)] = 10
    preauth_rate: Annotated[int, Field(ge=1)] = 300
    project_rate: Annotated[int, Field(ge=1)] = 600

    @field_validator("admin_origin", "ingestion_url", "grafana_url", "mcp_url")
    @classmethod
    def validate_client_url(cls, value: str) -> str:
        if not value:
            return value
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.query or url.fragment:
            raise ValueError("Use an HTTP(S) URL without credentials, query strings or fragments")
        return value.rstrip("/")

    @field_validator("admin_origin")
    @classmethod
    def validate_admin_origin(cls, value: str, info: ValidationInfo) -> str:
        origin = urlsplit(value)
        if not origin.hostname or origin.path:
            raise ValueError("TELEMETRY_ADMIN_ORIGIN must include only scheme, host and optional port")
        is_loopback = origin.hostname in {"localhost", "127.0.0.1", "::1"}
        if origin.scheme != "https" and not is_loopback and not info.data.get("allow_http_admin", False):
            raise ValueError(
                "TELEMETRY_ADMIN_ORIGIN requires HTTPS for network hosts. "
                "Set TELEMETRY_ALLOW_HTTP_ADMIN=true to opt in to HTTP on a private LAN."
            )
        return value

    @property
    def secure_cookie(self) -> bool:
        return self.admin_origin.startswith("https://")
