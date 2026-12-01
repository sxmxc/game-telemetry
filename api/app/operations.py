import json
import logging
import sqlite3
from threading import Lock
from time import monotonic

import httpx
from clickhouse_connect.driver.exceptions import ClickHouseError

from . import administration
from .config import Settings
from .ingestion import APIError
from .storage import TelemetryStorage

LOGGER = logging.getLogger("uvicorn.error")
STORAGE_ERRORS = (OSError, ValueError, ClickHouseError)


def log(level: int, event: str, **fields) -> None:
    LOGGER.log(level, json.dumps({"event": event, **fields}, separators=(",", ":")))


class RateLimiter:
    def __init__(self, max_buckets: int = 16_384):
        self.max_buckets = max_buckets
        self.window = -1
        self.counters: dict[tuple, int] = {}
        self.lock = Lock()

    def check(self, category: str, subject: str, limit: int) -> None:
        now = monotonic()
        window = int(now // 60)
        with self.lock:
            if window != self.window:
                self.counters.clear()
                self.window = window
            key = (category, subject)
            used = self.counters.get(key, 0)
            if used < limit and (used or len(self.counters) < self.max_buckets):
                self.counters[key] = used + 1
                return
        log(logging.WARNING, "rate_limited", category=category)
        raise APIError(
            429, "rate_limited", "Too many requests. Try again shortly.",
            headers={"Retry-After": str(60 - int(now % 60))},
        )


def check_sqlite(settings: Settings) -> bool:
    try:
        return administration.ready(settings.sqlite_path)
    except sqlite3.Error as error:
        log(logging.WARNING, "sqlite_unavailable", error=type(error).__name__)
        return False


def check_clickhouse(storage: TelemetryStorage) -> bool:
    try:
        return storage.ready()
    except STORAGE_ERRORS as error:
        log(logging.WARNING, "clickhouse_unavailable", error=type(error).__name__)
        return False


async def check_http(client: httpx.AsyncClient, url: str) -> str:
    try:
        response = await client.get(url)
        return "healthy" if response.is_success else "unhealthy"
    except httpx.HTTPError:
        return "unavailable"


def enrich_activity(projects: list[dict], storage: TelemetryStorage) -> list[dict]:
    try:
        activity = storage.activity([project["id"] for project in projects])
    except STORAGE_ERRORS as error:
        log(logging.WARNING, "activity_unavailable", error=type(error).__name__)
        return projects
    for project in projects:
        seen = activity.get(project["id"])
        project["last_ingestion"] = seen
        project["activity_status"] = "recent" if seen else "no_recent_events"
    return projects
