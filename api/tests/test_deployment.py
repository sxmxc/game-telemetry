"""Acceptance tests for an isolated live Compose deployment."""
import concurrent.futures
import importlib.util
import json
import os
import re
import shlex
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep, time
from urllib.parse import quote
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("fixture_generator", ROOT / "scripts" / "generate_test_data.py")
fixtures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixtures)
ORIGIN = os.getenv("TELEMETRY_ADMIN_ORIGIN", "http://localhost:8080")
INGEST = os.getenv("TELEMETRY_INGESTION_URL", "http://localhost:8081/v1/events")
GRAFANA = os.getenv("TELEMETRY_GRAFANA_URL", "http://localhost:3000")
DS = {"uid": "telemetry-clickhouse", "type": "grafana-clickhouse-datasource"}
COMPOSE = shlex.split(os.getenv("TELEMETRY_TEST_COMPOSE", "docker compose"))
COLUMNS = {
    "telemetry_grafana": "TELEMETRY_GRAFANA_DB_PASSWORD",
    "telemetry_monitor": "TELEMETRY_MONITOR_DB_PASSWORD",
    "telemetry_mcp": "TELEMETRY_MCP_DB_PASSWORD",
    "telemetry_writer": "TELEMETRY_WRITER_PASSWORD",
    "telemetry_activity": "TELEMETRY_ACTIVITY_PASSWORD",
    "telemetry_schema": "CLICKHOUSE_PASSWORD",
}


@pytest.fixture(scope="module")
def live():
    if os.getenv("TELEMETRY_RUN_INTEGRATION") != "1":
        pytest.skip("Set TELEMETRY_RUN_INTEGRATION=1 for an isolated running Compose deployment")
    assert httpx.get(INGEST.removesuffix("/v1/events") + "/health/ready").status_code == 200
    user = fixtures.Admin(ORIGIN, os.getenv("TELEMETRY_ADMIN_USERNAME", "admin"), os.environ["TELEMETRY_ADMIN_PASSWORD"])
    yield user
    user.request("/auth/logout", "POST")


@pytest.fixture(scope="module")
def synthetic(live):
    return fixtures.generate(live, INGEST, datetime.now(UTC) - timedelta(minutes=5), " " + uuid4().hex[:8])


@pytest.fixture()
def grafana(live):
    with httpx.Client(base_url=GRAFANA, auth=("admin", os.environ["TELEMETRY_GRAFANA_ADMIN_PASSWORD"]), timeout=25) as client:
        yield client


def ch(user, sql):
    return subprocess.run(COMPOSE + [
        "exec", "-T", "clickhouse", "bash", "-ec",
        'exec clickhouse-client --host 127.0.0.1 --user "$1" --password "$(printenv "$2")" --query "$3"',
        "--", user, COLUMNS[user], sql,
    ], cwd=ROOT, text=True, capture_output=True, timeout=30)


def test_live_ingestion_isolation_concurrency_and_conflicts(live):
    first, second = [live.request("/projects", "POST", {"name": f"Integration {uuid4().hex[:12]}"}) for _ in range(2)]
    credentials = [live.request(f"/projects/{p['id']}/keys", "POST", {"label": "Test producer"}) for p in (first, second)]
    unique = str(uuid4())
    event = {
        "event_id": unique, "event_name": "interface.signal",
        "timestamp": datetime.now(UTC).isoformat(),
        "properties": {"units": 4, "nested": {"flag": True, "array": [None, 3.5]}},
    }
    conflict = {**event, "event_name": "conflicting.payload", "properties": {"units": 99}}
    fixtures.submit(INGEST, credentials[0]["secret"], [event])
    batches = [(credentials[0]["secret"], [conflict]), (credentials[1]["secret"], [conflict])]
    batches += [(credentials[0]["secret"], [event]) for _ in range(4)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for task in [pool.submit(fixtures.submit, INGEST, secret, events) for secret, events in batches]:
            task.result()
    query = ch("telemetry_grafana",
               f"SELECT project_id, event_name, properties FROM telemetry.events WHERE event_id = '{unique}' FORMAT JSONEachRow")
    assert query.returncode == 0, query.stderr
    rows = {row["project_id"]: row for row in map(json.loads, query.stdout.splitlines())}
    assert len(query.stdout.splitlines()) == 2
    assert rows[first["id"]]["event_name"] == "interface.signal"
    assert json.loads(rows[first["id"]]["properties"]) == event["properties"]
    assert rows[second["id"]]["event_name"] == "conflicting.payload"

    tied_id = str(uuid4())
    tied = [{**base, "event_id": tied_id} for base in (event, conflict)]
    fixtures.submit(INGEST, credentials[0]["secret"], tied)
    fixtures.submit(INGEST, credentials[1]["secret"], list(reversed(tied)))
    tied_result = ch("telemetry_grafana", f"SELECT event_name FROM telemetry.events WHERE event_id = '{tied_id}'")
    assert tied_result.returncode == 0, tied_result.stderr
    tied_names = tied_result.stdout.splitlines()
    assert len(tied_names) == 2 and tied_names[0] == tied_names[1]

    assert live.request(f"/projects/{first['id']}")["activity_status"] == "recent"
    base = INGEST.removesuffix("/v1/events")
    assert httpx.get(base + "/api/admin/projects").status_code == 404
    assert httpx.get(base + "/openapi.json").status_code == 404
    assert httpx.post(INGEST, json={"events": [event]}).status_code == 401
    over_limit = httpx.post(INGEST, content=b"x" * 1_100_000, headers={
        "Authorization": "Bearer " + credentials[0]["secret"], "Content-Type": "application/json",
    })
    assert over_limit.status_code == 413 and over_limit.json()["error"]["code"] == "body_too_large"
    for p, credential in zip((first, second), credentials, strict=True):
        live.request(f"/projects/{p['id']}/keys/{credential['id']}", "DELETE")


def test_clickhouse_permissions_and_retention(live):
    for user in ("telemetry_grafana", "telemetry_mcp"):
        assert ch(user, "SELECT event_id FROM telemetry.events LIMIT 1").returncode == 0
        for sql in (
            "SELECT * FROM telemetry.events_ingest LIMIT 1",
            "SELECT * FROM telemetry.schema_migrations",
            "SELECT * FROM system.query_log LIMIT 1",
            "CREATE TABLE telemetry.denied (x UInt8) ENGINE = Memory",
            "INSERT INTO telemetry.events_ingest (project_id, event_id) VALUES (generateUUIDv4(), generateUUIDv4())",
            "SELECT * FROM url('http://localhost.invalid/', 'CSV', 'id UInt64')",
        ):
            result = ch(user, sql)
            assert result.returncode != 0, (user, sql)
            assert any(expected in result.stderr for expected in ("ACCESS_DENIED", "READONLY", "QUERY_IS_PROHIBITED", "HOST_IS_NOT_ALLOWED")), result.stderr
    assert ch("telemetry_writer", "SELECT * FROM telemetry.events LIMIT 1").returncode != 0
    assert ch("telemetry_activity", "SELECT * FROM telemetry.project_activity LIMIT 1").returncode == 0
    assert ch("telemetry_activity", "SELECT * FROM telemetry.events LIMIT 1").returncode != 0
    schema = ch("telemetry_schema", "SHOW CREATE TABLE telemetry.events_ingest")
    assert schema.returncode == 0, schema.stderr
    days = os.getenv("TELEMETRY_RETENTION_DAYS", "90")
    assert f"toIntervalDay({days})" in schema.stdout and "fsync_after_insert = 1" in schema.stdout
    assert ch("telemetry_schema", "SELECT max(version) FROM telemetry.schema_migrations").stdout.strip() == "1"
    expired = str(uuid4())
    insert = ch("telemetry_schema", f"""
INSERT INTO telemetry.events_ingest
    (project_id, event_id, event_name, timestamp, ingested_at, payload_hash, properties)
SELECT generateUUIDv4(), toUUID('{expired}'), 'expiration.fixture', now64(6),
    now64(6) - toIntervalDay({int(days) + 1}), repeat('0', 64), '{{}}'
""")
    assert insert.returncode == 0, insert.stderr
    assert ch("telemetry_grafana", f"SELECT count() FROM telemetry.events WHERE event_id = '{expired}'").stdout.strip() == "0"



def selector(text):
    return "v" + text.encode().hex().upper()


def query_grafana(client, target, selections=None, *, empty=False):
    selections = selections or {}
    raw = re.sub(r"\$\{(\w+):percentencode\}", lambda match: quote(selections.get(match[1], "~"), safe="~!*'()"), target["rawSql"])
    now = int(time() * 1000)
    start, end = (now + 3_600_000, now + 7_200_000) if empty else (now - 3_600_000, now + 1000)
    response = client.post("/api/ds/query", json={
        "from": str(start), "to": str(end),
        "queries": [{**target, "rawSql": raw, "intervalMs": 60_000, "maxDataPoints": 400}],
    })
    assert response.status_code == 200, response.text
    result = response.json()["results"][target["refId"]]
    assert not result.get("error"), result
    frames = result.get("frames", [])
    if not frames:
        return []
    frame = frames[0]
    fields = [field["name"] for field in frame["schema"]["fields"]]
    return [dict(zip(fields, row, strict=True)) for row in zip(*frame["data"]["values"])]


def test_grafana_imports_clickhouse_monitoring(grafana):
    uid = "clickhouse-monitoring"
    datasource_path = f"/api/datasources/uid/{uid}"
    assert grafana.get(datasource_path).status_code == 404
    org = grafana.get("/api/orgs/name/ClickHouse%20Operations")
    assert org.status_code == 200, org.text
    grafana.headers["X-Grafana-Org-Id"] = str(org.json()["id"])
    assert grafana.get("/api/datasources/uid/telemetry-clickhouse").status_code == 404
    health = grafana.get(f"{datasource_path}/health")
    assert health.status_code == 200 and health.json()["status"] == "OK", health.text

    result = ch("telemetry_schema", "SYSTEM FLUSH LOGS")
    assert result.returncode == 0, result.stderr
    for sql in (
        "SELECT exception FROM system.query_log LIMIT 1",
        "SELECT * FROM telemetry.events LIMIT 1",
        "SELECT * FROM telemetry.events_ingest LIMIT 1",
        "CREATE TABLE telemetry.denied (x UInt8) ENGINE = Memory",
    ):
        result = ch("telemetry_monitor", sql)
        assert result.returncode != 0 and any(
            error in result.stderr for error in ("ACCESS_DENIED", "READONLY", "QUERY_IS_PROHIBITED")
        ), result.stderr
    result = ch("telemetry_monitor", "SELECT * FROM remote('clickhouse:9000', 'system', 'one')")
    assert result.returncode != 0 and "UNACCEPTABLE_URL" in result.stderr, result.stderr

    bundles = grafana.get("/api/plugins/grafana-clickhouse-datasource/dashboards")
    assert bundles.status_code == 200, bundles.text
    imported = {dashboard["path"]: dashboard for dashboard in bundles.json() if dashboard["imported"]}
    assert set(imported) == {
        f"dashboards/{name}.json" for name in ("system-dashboards", "query-analysis", "data-analysis", "cluster-analysis")
    }
    panels_with_data = set()
    for bundle in imported.values():
        response = grafana.get(f"/api/dashboards/uid/{bundle['uid']}")
        assert response.status_code == 200, response.text
        dashboard = response.json()
        assert dashboard["meta"]["folderUid"] == uid
        for panel in dashboard["dashboard"]["panels"]:
            for target in panel.get("targets", []):
                sql = target["rawSql"].replace("$__interval_s", "60").replace(
                    "${database:singlequote}", "'telemetry'"
                ).replace("${table:singlequote}", "'events_ingest'").replace("${query_log}", "system.query_log")
                # Exercise the default All selection for the query log filters.
                sql = re.sub(r"\$__conditionalAll\([^\n]+\)", "1=1", sql)
                rows = query_grafana(grafana, {**target, "datasource": {**DS, "uid": uid}, "rawSql": sql})
                if rows:
                    panels_with_data.add(panel.get("title"))
    assert {"CPU Usage (cores)", "Query time distribution", "Disk usage"} <= panels_with_data


def test_grafana_provisions_and_executes_all_panels(grafana, synthetic):
    source = grafana.get("/api/datasources/uid/telemetry-clickhouse/health")
    assert source.status_code == 200 and source.json()["status"] == "OK", source.text
    found = {}
    for file in sorted((ROOT / "grafana" / "dashboards").glob("*.json")):
        uid = file.stem
        response = grafana.get("/api/dashboards/uid/" + uid)
        assert response.status_code == 200, response.text
        assert response.json()["meta"]["provisioned"] is True
        dash = response.json()["dashboard"]
        found[uid] = dash
        for fixture, metric, outcome, match, group in [
            (synthetic[0], "latency_ms", "ack", "true", "route"),
            (synthetic[1], "weight_kg", "verdict", '"approved"', "owner's \\ category"),
        ]:
            selections = {
                "project_id": selector(fixture["project_id"]), "event_name": selector(fixture["event_name"]),
                "event_property": selector(group), "numeric_property": selector(metric),
                "outcome_property": selector(outcome), "outcome_value": selector(match),
                "session_id": selector("session-01"), "run_id": selector("run-01"),
            }
            for variable in dash["templating"]["list"]:
                values = query_grafana(grafana, {
                    "refId": "A", "datasource": DS, "editorType": "sql", "format": 1, "rawSql": variable["query"],
                }, selections)
                if variable["name"] == "event_name":
                    assert fixture["event_name"] in [v["__text"] for v in values]
                if variable["name"] == "numeric_property":
                    assert metric in [v["__text"] for v in values]
            result = {p["title"]: query_grafana(grafana, p["targets"][0], selections) for p in dash["panels"]}
            if uid == "telemetry-overview":
                assert result["Total events"] == [{"value": fixture["events"]}]
                assert query_grafana(grafana, dash["panels"][0]["targets"][0], selections, empty=True) == [{"value": 0}]
            if uid == "telemetry-numeric":
                stats = result["Summary statistics"][0]
                assert stats["mean"] == stats["median"] == (25 if metric == "latency_ms" else 7.5)
                assert result["Sample quality"] == ([{"valid": 4, "missing": 1, "invalid": 3}]
                                                   if metric == "latency_ms" else [{"valid": 3, "missing": 1, "invalid": 1}])
            if uid == "telemetry-outcomes":
                rates = result["Outcome rate by group"][0]
                assert rates["matching"] == 2
                assert rates["valid_observations"] == (5 if outcome == "ack" else 4)
                assert rates["outcome_percent"] == (40.0 if outcome == "ack" else 50.0)
            if uid == "telemetry-revisions":
                first_group = next(row for row in result["Numeric comparison"] if row["version"] == "1.0" and row["balance_revision"] == "A")
                assert first_group["samples"] == 2
                assert first_group["mean"] == (20 if metric == "latency_ms" else 7.5)
            if uid == "telemetry-timeline":
                assert result["Session timeline"][0]["elapsed_ms"] == 0
                assert result["Run timeline"][0]["elapsed_ms"] == 0
    if os.getenv("TELEMETRY_E2E_SOURCE") == "1":
        projects = query_grafana(grafana, found["telemetry-overview"]["panels"][0]["targets"][0], empty=False)
        assert projects[0]["value"] >= 16
        independent = query_grafana(grafana, {
            "refId": "A", "datasource": DS, "format": 1, "editorType": "sql",
            "rawSql": "SELECT DISTINCT project_id, event_name, properties FROM telemetry.events WHERE event_name = 'unexpected.signal.new'",
        })
        assert independent and json.loads(independent[-1]["properties"])["independent_sample"] == 71.25
        explorer = found["telemetry-events"]
        selected = {"project_id": selector(independent[-1]["project_id"]), "event_name": selector("unexpected.signal.new")}
        dynamic = query_grafana(grafana, explorer["panels"][1]["targets"][0], selected)
        assert any(v["property"] == "independent_sample" for v in dynamic)


def test_restart_keeps_telemetry_and_imported_dashboards(live, grafana, synthetic):
    if os.getenv("TELEMETRY_TEST_RESTART") != "1":
        pytest.skip("Enable restart checks only on a disposable stack")
    uid = "independent-" + uuid4().hex[:12]
    imported = grafana.post("/api/dashboards/db", json={
        "dashboard": {"uid": uid, "title": uid, "schemaVersion": 41, "panels": []}, "overwrite": False,
    })
    assert imported.status_code == 200, imported.text
    subprocess.run(COMPOSE + ["restart", "api", "clickhouse", "grafana"], cwd=ROOT, check=True, timeout=60, capture_output=True)
    for _ in range(45):
        try:
            if httpx.get(INGEST.removesuffix("/v1/events") + "/health/ready", timeout=2).is_success and grafana.get("/api/health").is_success:
                break
        except httpx.HTTPError:
            pass
        sleep(1)
    try:
        assert live.request(f"/projects/{synthetic[0]['project_id']}")["activity_status"] == "recent"
        assert grafana.get("/api/dashboards/uid/" + uid).json()["meta"]["provisioned"] is False
    finally:
        grafana.delete("/api/dashboards/uid/" + uid)


class MCPClient:
    def __init__(self, url, token):
        self.url = url
        self.client = httpx.Client(timeout=25, headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + token,
            "MCP-Protocol-Version": "2025-11-25",
        })
        self.request_id = 0
        self.call("initialize", {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "telemetry-verification", "version": "1.0"},
        })
        response = self.client.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert response.status_code in {200, 202}, response.text

    def call(self, method, params=None):
        self.request_id += 1
        message = {"jsonrpc": "2.0", "id": self.request_id, "method": method, "params": params or {}}
        with self.client.stream("POST", self.url, json=message) as response:
            if not response.is_success:
                pytest.fail(f"MCP {method} returned {response.status_code}: {response.read().decode()}")
            if session := response.headers.get("Mcp-Session-Id"):
                self.client.headers["Mcp-Session-Id"] = session
            if "text/event-stream" in response.headers.get("content-type", ""):
                payload = next(
                    value for line in response.iter_lines() if line.startswith("data: ")
                    and (value := json.loads(line[6:])).get("id") == self.request_id
                )
            else:
                response.read()
                payload = response.json()
        assert "error" not in payload, payload
        return payload["result"]

    def tool(self, name, arguments=None, *, reject=False):
        result = self.call("tools/call", {"name": name, "arguments": arguments or {}})
        assert bool(result.get("isError", False)) is reject, result
        if not reject:
            return json.loads(result["content"][0]["text"])


def test_mcp_transport_queries_and_permissions(live, synthetic):
    url = os.getenv("TELEMETRY_MCP_URL")
    if not url:
        pytest.skip("Configure the optional MCP profile and URL")
    assert httpx.get(url.removesuffix("/mcp") + "/health").status_code == 200
    assert httpx.post(url, json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
                      headers={"Accept": "application/json, text/event-stream"}).status_code == 401
    mcp = MCPClient(url, os.environ["TELEMETRY_MCP_TOKEN"])
    try:
        assert {t["name"] for t in mcp.call("tools/list")["tools"]} >= {"list_tables", "list_databases", "run_query"}
        assert "telemetry" in str(mcp.tool("list_databases"))
        tables = mcp.tool("list_tables", {"database": "telemetry", "like": "events"})["tables"]
        assert tables and "properties" in str(tables)
        for fixture, metric, outcome, match, count, mean in [
            (synthetic[0], "latency_ms", "ack", "true", 4, 25),
            (synthetic[1], "weight_kg", "verdict", '"approved"', 3, 7.5),
        ]:
            params = {"project": fixture["project_id"], "event": fixture["event_name"], "metric": metric, "outcome": outcome, "match": match}
            result = mcp.tool("run_query", {"query": """
WITH JSONExtractRaw(properties, {metric:String}) AS sample,
    JSONExtractRaw(properties, {outcome:String}) AS observed,
    JSONType(sample) IN ('UInt64', 'Int64', 'Double') AS numeric,
    JSONType(observed) IN ('UInt64', 'Int64', 'Double', 'String', 'Bool') AS is_valid
SELECT countIf(numeric) AS samples, avgIf(toFloat64OrNull(sample), numeric) AS mean,
    countIf(observed = {match:String}) AS matching, countIf(is_valid) AS valid,
    uniqExact(balance_revision) AS revisions, count(session_id) AS sessions, count(run_id) AS runs
FROM telemetry.events WHERE project_id = {project:UUID} AND event_name = {event:String}
""", "params": params})
            values = result["rows"][0]
            row = values if isinstance(values, dict) else dict(zip(result["columns"], values))
            assert (row["samples"], row["mean"], row["matching"], row["revisions"]) == (count, mean, 2, 2)
            assert row["valid"] == (5 if metric == "latency_ms" else 4)
            assert row["sessions"] > 0 and row["runs"] > 0
        if os.getenv("TELEMETRY_E2E_SOURCE") == "1":
            independent = mcp.tool("run_query", {"query": """
SELECT project_id, event_name, JSONExtractFloat(properties, 'independent_sample') AS value
FROM telemetry.events WHERE event_name = 'unexpected.signal.new' LIMIT 1
"""})
            assert "71.25" in str(independent)
        for statement in (
            "CREATE TABLE telemetry.denied (x UInt8) ENGINE=Memory",
            "INSERT INTO telemetry.events_ingest (project_id) VALUES (generateUUIDv4())",
            "SELECT * FROM system.query_log LIMIT 1",
        ):
            mcp.tool("run_query", {"query": statement}, reject=True)
    finally:
        mcp.client.close()


def test_ingestion_survives_analytics_outage_and_rejects_storage_outage(live):
    if os.getenv("TELEMETRY_TEST_RESTART") != "1":
        pytest.skip("Enable outage checks only on a disposable stack")
    project = live.request("/projects", "POST", {"name": f"Outage test {uuid4().hex[:8]}"})
    project_id = project["id"]
    key = live.request(f"/projects/{project_id}/keys", "POST", {"label": "Availability test"})
    credential = {"Authorization": "Bearer " + key["secret"]}
    probes = INGEST.removesuffix("/v1/events") + "/health/"
    data = {"events": [{"event_id": str(uuid4()), "event_name": "probe.recorded", "timestamp": datetime.now(UTC).isoformat()}]}
    analytics = ["web", "grafana"]
    if os.getenv("TELEMETRY_MCP_URL"):
        analytics.append("mcp")
    compose = COMPOSE + (["--profile", "mcp"] if "mcp" in analytics else [])

    def service(command, *names):
        subprocess.run(compose + [command, *names], cwd=ROOT, check=True, capture_output=True, timeout=65)

    try:
        service("stop", *analytics)
        assert httpx.get(probes + "ready").status_code == 200
        assert httpx.post(INGEST, json=data, headers=credential).status_code == 202
        service("stop", "clickhouse")
        assert httpx.get(probes + "live", timeout=10).status_code == 200
        assert httpx.get(probes + "ready", timeout=10).status_code == 503
        failure = httpx.post(INGEST, json=data, headers=credential, timeout=12)
        assert failure.status_code == 503 and failure.json()["error"]["code"] == "storage_unavailable"
    finally:
        service("start", "clickhouse")
        service("start", *analytics)
        for _ in range(45):
            try:
                if httpx.get(probes + "ready", timeout=3).is_success:
                    break
            except httpx.HTTPError:
                pass
            sleep(1)
        assert httpx.get(probes + "ready", timeout=10).is_success
        live.request(f"/projects/{project_id}/keys/{key['id']}", "DELETE")
