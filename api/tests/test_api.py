import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.administration import digest, initialize
from app.config import Settings
from app.main import create_app

ORIGIN = "http://localhost:8080"
PASSWORD = "example-strong-test-password"


def test_admin_origin_requires_https_by_default_for_network_hosts_without_logging_inputs():
    with pytest.raises(ValidationError) as failure:
        Settings(admin_origin="http://docker-host.example:8080", admin_password=PASSWORD, allow_http_admin=False)
    message = str(failure.value)
    assert "TELEMETRY_ADMIN_ORIGIN requires HTTPS" in message
    assert "docker-host.example" not in message
    assert PASSWORD not in message
    assert not Settings(admin_origin=ORIGIN).secure_cookie
    assert Settings(admin_origin="https://docker-host.example").secure_cookie
    assert not Settings(admin_origin="http://docker-host.example:8080", allow_http_admin=True).secure_cookie


class StorageProbe:
    def __init__(self):
        self.writes = []
        self.available = True

    def ready(self):
        return self.available

    def insert(self, project, events):
        if not self.available:
            raise OSError("storage is down")
        self.writes.append((project, events))

    def activity(self, projects):
        return {}

    def close(self):
        pass


@pytest.fixture
def setup(tmp_path):
    settings = Settings(sqlite_path=tmp_path / "admin.sqlite3", admin_password=PASSWORD)
    storage = StorageProbe()
    with TestClient(create_app(settings, storage)) as client:
        yield client, settings, storage


def login(client):
    response = client.post("/api/admin/auth/login", headers={"Origin": ORIGIN}, json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


def project(client, administrator, name="Transport trials"):
    response = client.post("/api/admin/projects", headers=administrator, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def key(client, administrator, project_id):
    response = client.post(f"/api/admin/projects/{project_id}/keys", headers=administrator, json={"label": "Test producer"})
    assert response.status_code == 201, response.text
    return response.json()


def event(**fields):
    result = {"event_id": str(uuid4()), "event_name": "unplanned.signal / 🚦", "timestamp": "2026-02-01T10:00:00.123456+03:30"}
    return {**result, **fields}


def ingest(client, keys, *events):
    return client.post("/v1/events", headers={"Authorization": f"Bearer {keys['secret']}"}, json={"events": list(events)})


def test_project_and_key_lifecycle(setup):
    client, settings, storage = setup
    assert client.get("/api/admin/projects").status_code == 401
    auth = login(client)
    assert client.post("/api/admin/projects", headers={"Origin": ORIGIN}, json={"name": "X"}).status_code == 403
    assert client.post("/api/admin/projects", headers={**auth, "Origin": "https://example.org"}, json={"name": "X"}).status_code == 403
    pid = project(client, auth)
    other = project(client, auth)
    keys = key(client, auth, pid)
    overlap = key(client, auth, pid)
    assert keys["secret"] != overlap["secret"]
    assert len(keys["secret"]) == 47
    with sqlite3.connect(settings.sqlite_path) as conn:
        stored = conn.execute("SELECT digest FROM ingestion_keys WHERE id = ?", (keys["id"],)).fetchone()[0]
        assert stored == digest(keys["secret"])
        assert keys["secret"].encode() not in settings.sqlite_path.read_bytes()
    listed = client.get(f"/api/admin/projects/{pid}/keys").json()
    assert len(listed) == 2 and all("secret" not in item for item in listed)
    path = f"/api/admin/projects/{pid}"
    assert client.patch(path, headers=auth, json={"name": "Renamed"}).json()["id"] == pid
    key_url = path + "/keys/" + keys["id"]
    assert client.patch(key_url, headers=auth, json={"label": "Updated"}).json()["label"] == "Updated"
    assert client.delete(f"/api/admin/projects/{other}/keys/{keys['id']}", headers=auth).status_code == 404
    assert client.delete(key_url, headers=auth).status_code == 204
    assert ingest(client, keys, event()).status_code == 401
    assert ingest(client, overlap, event()).status_code == 202
    assert storage.writes[-1][0] == pid
    assert client.patch(path, headers=auth, json={"enabled": False}).status_code == 200
    assert ingest(client, overlap, event()).json()["error"]["code"] == "invalid_key"
    assert client.patch(path, headers=auth, json={"enabled": True}).status_code == 200
    assert ingest(client, overlap, event()).status_code == 202
    assert client.post("/api/admin/auth/logout", headers=auth).status_code == 204
    assert client.get("/api/admin/projects", headers={"Authorization": f"Bearer {keys['secret']}"}).status_code == 401


def test_arbitrary_typed_events_and_timestamp(setup):
    client, _, storage = setup
    auth = login(client)
    pid = project(client, auth)
    keys = key(client, auth, pid)
    props = {"text": "3", "whole": 3, "decimal": 3.5, "flag": False, "null": None, "nested": [2, {"key": "é"}]}
    receipt = ingest(client, keys, event(properties=props, source="simulation | custom"))
    assert receipt.status_code == 202, receipt.text
    assert receipt.json() == {"accepted": 1}
    stored_project, [(stored, raw, _)] = storage.writes[-1]
    assert stored_project == pid and json.loads(raw) == props
    assert stored.timestamp == datetime(2026, 2, 1, 6, 30, 0, 123456, tzinfo=UTC)
    assert stored.player_id is stored.session_id is stored.run_id is None


@pytest.mark.parametrize("bad_fields", [
    {"timestamp": "2026-01-01T00:00:00"},
    {"timestamp": 1767225600},
    {"event_id": "unknown"},
    {"event_name": "  "},
    {"event_name": 123},
    {"project_id": str(uuid4())},
    {"properties": [1, 2]},
    {"properties": {"nested": {"number": 2**64}}},
    {"properties": {"unicode": "\ud800"}},
    {"source": "s" * 257},
])
def test_rejects_entire_invalid_batch(setup, bad_fields):
    client, _, storage = setup
    auth = login(client)
    keys = key(client, auth, project(client, auth))
    if bad_fields == {"properties": {"unicode": "\ud800"}}:
        payload = json.dumps({"events": [event(), event(**bad_fields)]}, ensure_ascii=True)
        result = client.post("/v1/events", content=payload, headers={
            "Authorization": "Bearer " + keys["secret"], "Content-Type": "application/json",
        })
    else:
        result = ingest(client, keys, event(), event(**bad_fields))
    assert result.status_code == 422, result.text
    assert not storage.writes
    assert "input" not in result.json()["error"]


def test_request_stream_batch_and_event_limits(tmp_path):
    settings = Settings(sqlite_path=tmp_path / "admin.sqlite3", admin_password=PASSWORD,
                        max_body_bytes=1024, max_event_bytes=256, max_batch_events=1,
                        max_property_depth=3, max_property_nodes=8, project_rate=20)
    storage = StorageProbe()
    with TestClient(create_app(settings, storage)) as client:
        auth = login(client)
        keys = key(client, auth, project(client, auth))
        header = {"Authorization": f"Bearer {keys['secret']}", "Content-Type": "application/json"}
        assert client.post("/v1/events", content=b"x" * 1100, headers=header).status_code == 413
        assert client.post("/v1/events", content=iter([b"x" * 700, b"x" * 400]), headers=header).status_code == 413
        assert ingest(client, keys, event(), event()).status_code == 413
        assert ingest(client, keys, event(properties={"long": "z" * 300})).status_code == 413
        assert ingest(client, keys, event(properties={"outer": {"inner": {"last": True}}})).status_code == 422
        assert ingest(client, keys, event(properties={"numbers": list(range(12))})).status_code == 422
        assert client.post("/v1/events", content=b'{"events":[],"events":[]}', headers=header).status_code == 422
        assert client.post("/v1/events", content=b'{"events":[NaN]}', headers=header).status_code == 422
        invalid = json.dumps({"events": [event(properties={"n": "number"})]}).replace('"number"', '1e1300')
        assert client.post("/v1/events", content=invalid, headers=header).status_code == 422
        assert not storage.writes


def test_storage_failure_and_readiness(setup):
    client, settings, storage = setup
    auth = login(client)
    keys = key(client, auth, project(client, auth))
    assert client.get("/health/ready").status_code == 200
    storage.available = False
    assert ingest(client, keys, event()).status_code == 503
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health/live").status_code == 200
    storage.available = True
    settings.sqlite_path.rename(settings.sqlite_path.with_suffix(".missing"))
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health/live").status_code == 200


def test_session_and_sqlite_persist_then_expire(tmp_path):
    settings = Settings(sqlite_path=tmp_path / "admin.sqlite3", admin_password=PASSWORD)
    with TestClient(create_app(settings, StorageProbe())) as client:
        auth = login(client)
        pid = project(client, auth)
        keys = key(client, auth, pid)
        cookie = client.cookies.get("telemetry_session")
    settings.admin_password = ""
    initialize(settings)
    with TestClient(create_app(settings, StorageProbe())) as client:
        client.cookies.set("telemetry_session", cookie)
        assert client.get("/api/admin/projects").json()[0]["id"] == pid
        assert ingest(client, keys, event()).status_code == 202
        with sqlite3.connect(settings.sqlite_path) as conn:
            conn.execute("UPDATE sessions SET expires_at = 0")
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert client.get("/api/admin/auth/me").status_code == 401


def test_rate_limit(tmp_path):
    settings = Settings(sqlite_path=tmp_path / "admin.sqlite3", admin_password=PASSWORD, login_rate=1, project_rate=1)
    with TestClient(create_app(settings, StorageProbe())) as client:
        auth = login(client)
        keys = key(client, auth, project(client, auth))
        assert ingest(client, keys, event()).status_code == 202
        response = ingest(client, keys, event())
        assert response.status_code == 429 and response.headers["retry-after"].isdigit()
        assert client.post("/api/admin/auth/login", headers={"Origin": ORIGIN},
                           json={"username": "admin", "password": "wrong"}).status_code == 429
