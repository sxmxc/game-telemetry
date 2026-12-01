"""Configure the operations organization and import Grafana's plugin dashboards."""

import base64
import json
import os
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

GRAFANA = "http://127.0.0.1:3000"
ORGANIZATION = "ClickHouse Operations"
DATASOURCE = "ClickHouse Monitoring"
UID = "clickhouse-monitoring"
PLUGIN = "grafana-clickhouse-datasource"
DASHBOARDS = {
    "dashboards/system-dashboards.json",
    "dashboards/query-analysis.json",
    "dashboards/data-analysis.json",
    "dashboards/cluster-analysis.json",
}


def request(path, *, method="GET", body=None, org_id=None, missing_ok=False):
    token = base64.b64encode(
        f"admin:{os.environ['GF_SECURITY_ADMIN_PASSWORD']}".encode()
    ).decode()
    headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
    if org_id is not None:
        headers["X-Grafana-Org-Id"] = str(org_id)
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(GRAFANA + path, data, headers, method=method), timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404 and missing_ok:
            return None
        raise SystemExit(f"Grafana {method} {path} failed with HTTP {error.code}") from None


def main():
    # The Compose post-start hook runs while Grafana is still starting up.
    deadline = monotonic() + 180
    while True:
        try:
            with urlopen(f"{GRAFANA}/api/health", timeout=3):
                break
        except (URLError, TimeoutError):
            if monotonic() >= deadline:
                raise SystemExit("Timed out waiting for Grafana startup") from None
            sleep(1)

    org = request(f"/api/orgs/name/{quote(ORGANIZATION)}", missing_ok=True)
    if org is None:
        created = request("/api/orgs", method="POST", body={"name": ORGANIZATION})
        org_id = created["orgId"]
    else:
        org_id = org["id"]

    datasource = {
        "name": DATASOURCE,
        "uid": UID,
        "type": PLUGIN,
        "access": "proxy",
        "isDefault": True,
        "jsonData": {
            "host": "clickhouse",
            "port": 8123,
            "protocol": "http",
            "secure": False,
            "username": "telemetry_monitor",
            "defaultDatabase": "system",
            "dialTimeout": 5,
            "queryTimeout": 15,
        },
        "secureJsonData": {"password": os.environ["TELEMETRY_MONITOR_DB_PASSWORD"]},
    }
    datasource_path = f"/api/datasources/uid/{UID}"
    if request(datasource_path, org_id=org_id, missing_ok=True) is None:
        request("/api/datasources", method="POST", body=datasource, org_id=org_id)
    else:
        request(datasource_path, method="PUT", body=datasource, org_id=org_id)

    health = request(f"{datasource_path}/health", org_id=org_id)
    if health["status"] != "OK":
        raise SystemExit("Grafana could not connect using the ClickHouse monitoring datasource")

    if request(f"/api/folders/{UID}", org_id=org_id, missing_ok=True) is None:
        request("/api/folders", method="POST", body={"uid": UID, "title": DATASOURCE}, org_id=org_id)

    bundled = request(f"/api/plugins/{PLUGIN}/dashboards", org_id=org_id)
    dashboards = {item["path"]: item for item in bundled if item.get("path") in DASHBOARDS}
    if dashboards.keys() != DASHBOARDS:
        raise SystemExit(f"Missing bundled ClickHouse dashboards: {', '.join(sorted(DASHBOARDS - dashboards.keys()))}")
    for path, dashboard in dashboards.items():
        if dashboard["imported"]:
            continue
        request("/api/dashboards/import", method="POST", org_id=org_id, body={
            "pluginId": PLUGIN,
            "path": path,
            "overwrite": False,
            "folderUid": UID,
            "inputs": [{"name": "*", "type": "datasource", "pluginId": PLUGIN, "value": DATASOURCE}],
        })
    print(f"{len(dashboards)} bundled ClickHouse dashboards are available in {ORGANIZATION}")


if __name__ == "__main__":
    main()
