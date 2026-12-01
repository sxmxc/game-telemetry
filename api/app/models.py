from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, strict=True)]
Metadata = Annotated[str, StringConstraints(min_length=1, max_length=256, strict=True)]
EventName = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"\S", strict=True)]


def utc_timestamp(value: datetime) -> datetime:
    value = value.astimezone(UTC)
    if not 1900 <= value.year <= 2299:
        raise ValueError("Timestamp is outside the supported range")
    return value


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Event(Input):
    event_id: UUID
    event_name: EventName
    timestamp: Annotated[AwareDatetime, AfterValidator(utc_timestamp)]
    player_id: Metadata | None = None
    session_id: Metadata | None = None
    run_id: Metadata | None = None
    version: Metadata | None = None
    balance_revision: Metadata | None = None
    platform: Metadata | None = None
    environment: Metadata | None = None
    source: Metadata | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class EventBatch(Input):
    events: list[Event] = Field(min_length=1)


class Receipt(BaseModel):
    accepted: int


class Login(Input):
    username: Text
    password: Annotated[str, StringConstraints(min_length=1, max_length=512, strict=True)]


class Identity(BaseModel):
    username: str
    csrf_token: str


class ProjectInput(Input):
    name: Text


class ProjectPatch(Input):
    name: Text | None = None
    enabled: Annotated[bool, Field(strict=True)] | None = None

    @model_validator(mode="after")
    def has_update(self) -> "ProjectPatch":
        if self.name is None and self.enabled is None:
            raise ValueError("Provide a name or enabled state")
        return self


class Project(BaseModel):
    id: str
    name: str
    enabled: bool
    active_keys: int
    created_at: datetime
    updated_at: datetime
    last_ingestion: datetime | None = None
    activity_status: Literal["recent", "no_recent_events", "unavailable"] = "unavailable"


class KeyInput(Input):
    label: Text


class Key(BaseModel):
    id: str
    project_id: str
    label: str
    prefix: str
    created_at: datetime
    revoked_at: datetime | None


class NewKey(Key):
    secret: str


HealthStatus = Literal["healthy", "unhealthy", "unavailable", "unconfigured", "disabled"]


class System(BaseModel):
    version: str
    retention_days: int
    activity_window_days: int
    services: dict[str, HealthStatus]


class Connections(BaseModel):
    ingestion_url: str
    grafana_url: str | None
    mcp_url: str | None
