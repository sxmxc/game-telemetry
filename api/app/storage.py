import json
from datetime import UTC, datetime
from threading import Lock

import clickhouse_connect

from .config import Settings
from .models import Event

DATABASE = "telemetry"
ACTIVITY_DAYS = 7
EVENT_COLUMNS = tuple(Event.model_fields)
INSERT_COLUMNS = ("project_id", "ingested_at", "payload_hash", *EVENT_COLUMNS)


class TelemetryStorage:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.clients = {}
        self.lock = Lock()

    def client(self, user: str):
        with self.lock:
            if user not in self.clients:
                password = (
                    self.settings.writer_password if user == "telemetry_writer"
                    else self.settings.activity_password
                )
                self.clients[user] = clickhouse_connect.get_client(
                    host=self.settings.clickhouse_host,
                    port=self.settings.clickhouse_port,
                    username=user,
                    password=password,
                    database=DATABASE,
                    connect_timeout=self.settings.http_timeout,
                    send_receive_timeout=self.settings.http_timeout,
                    autogenerate_session_id=False,
                    query_retries=0,
                )
            return self.clients[user]

    def ready(self) -> bool:
        writer = self.client("telemetry_writer")
        return (
            str(writer.command("EXISTS TABLE telemetry.events_ingest")) == "1"
            and str(writer.command("CHECK GRANT INSERT ON telemetry.events_ingest")) == "1"
        )

    def insert(self, project_id: str, events: list[tuple[Event, str, str]]) -> None:
        # One server timestamp gives the whole batch the same monthly partition.
        now = datetime.now(UTC)
        rows = [
            (project_id, now, fingerprint, *(
                properties if name == "properties" else getattr(event, name) for name in EVENT_COLUMNS
            ))
            for event, properties, fingerprint in events
        ]
        writer = self.client("telemetry_writer")
        context = writer.create_insert_context(
            "events_ingest", column_names=INSERT_COLUMNS, settings={"async_insert": 0}
        )
        # Keep the bounded request in one Native block, including large customized batches.
        context.req_block_size = len(rows)
        writer.insert(data=rows, context=context)

    def activity(self, project_ids: list[str]) -> dict:
        if not project_ids:
            return {}
        result = self.client("telemetry_activity").query(
            """SELECT project_id, max(ingested_at) FROM telemetry.project_activity
            WHERE project_id IN {projects:Array(UUID)} GROUP BY project_id""",
            parameters={"projects": project_ids},
        )
        return {str(project): seen.replace(tzinfo=UTC) for project, seen in result.result_rows}

    def close(self) -> None:
        for client in self.clients.values():
            client.close()


def encode_json(value) -> str:
    # ASCII escaping also keeps control characters and arbitrary property keys safe in clients.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
