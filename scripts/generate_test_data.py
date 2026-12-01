#!/usr/bin/env python3
"""Create two synthetic projects via the admin API and submit repeatable events via HTTP."""
import argparse
import getpass
import json
import os
from datetime import UTC, datetime, timedelta
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
from uuid import UUID, uuid5

APPLICATIONS = [
    (
        "Synthetic · Dispatch lab", "dispatch.evaluated", "latency_ms", "ack",
        [10, 20, 30.0, 40, None, "30", ..., True],
        [True, False, True, False, None, "true", ..., {}],
    ),
    (
        "Synthetic · Catalog audit", "catalog.reviewed", "weight_kg", "verdict",
        [2.5, 7.5, 12.5, None, ...],
        ["approved", "held", "approved", "held", None],
    ),
]


class Admin:
    def __init__(self, origin, username, password):
        self.origin = origin.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf = ""
        self.csrf = self.request("/auth/login", "POST", {"username": username, "password": password})["csrf_token"]

    def request(self, path, method="GET", value=None):
        headers = {"Origin": self.origin, "X-CSRF-Token": self.csrf}
        if value is not None:
            headers["Content-Type"] = "application/json"
        with self.opener.open(Request(
            self.origin + "/api/admin" + path,
            json.dumps(value).encode() if value is not None else None, headers, method=method,
        ), timeout=15) as response:
            return json.load(response) if response.status != 204 else None


def submit(endpoint, key, events):
    request = Request(endpoint, json.dumps({"events": events}).encode(), {
        "Authorization": "Bearer " + key, "Content-Type": "application/json",
    })
    with urlopen(request, timeout=20) as response:
        receipt = json.load(response)
        if response.status != 202 or receipt["accepted"] != len(events):
            raise RuntimeError("The server did not confirm the complete batch")


def fixture_events(project, event_name, metric_name, outcome_name, metrics, outcomes, anchor):
    events = []
    for i, (metric, outcome) in enumerate(zip(metrics, outcomes, strict=True)):
        if event_name.startswith("dispatch"):
            properties = {"route": ["local", "relay"][i % 2], "context": {"segments": [1, {"enabled": True}]}}
        else:
            properties = {"owner's \\ category": ["paper", "glass"][i % 2], "labels": ["sample", None], "fragile": i % 2 == 0}
        if metric is not ...:
            properties[metric_name] = metric
        if outcome is not ...:
            properties[outcome_name] = outcome
        event = {
            "event_id": str(uuid5(UUID(project), f"fixture:{event_name}:{i}")),
            "event_name": event_name,
            "timestamp": (anchor + timedelta(seconds=i)).isoformat(),
            "version": "1.0" if i < 3 else "1.1",
            "balance_revision": "A" if i % 2 == 0 else "B",
            "environment": "test",
            "platform": "linux" if i % 2 == 0 else "windows",
            "source": "human" if i % 3 == 0 else "simulation",
            "properties": properties,
        }
        if i % 3 == 0:
            event.update(player_id=f"actor-{i % 2}", session_id="session-01")
        elif i % 3 == 1:
            event.update(run_id="run-01")
        events.append(event)
    events.append({
        "event_id": str(uuid5(UUID(project), f"fixture:{event_name}:later")),
        "event_name": event_name + ".completed",
        "timestamp": (anchor + timedelta(seconds=30)).isoformat(),
        "properties": {"completed": True, "observations": len(metrics)},
    })
    return events


def generate(admin, endpoint, anchor, suffix=""):
    projects = []
    existing = {project["name"]: project for project in admin.request("/projects")}
    for name, event_name, metric, outcome, numbers, results in APPLICATIONS:
        name += suffix
        project = existing.get(name) or admin.request("/projects", "POST", {"name": name})
        project_id = project["id"]
        key = admin.request(f"/projects/{project_id}/keys", "POST", {"label": "Synthetic fixture generator"})
        try:
            events = fixture_events(project_id, event_name, metric, outcome, numbers, results, anchor)
            submit(endpoint, key["secret"], events)
            submit(endpoint, key["secret"], events)
            submit(endpoint, key["secret"], events[1:4])
            conflict = {**events[0], "properties": {"conflicting_payload": True}}
            submit(endpoint, key["secret"], [conflict, events[-1]])
        finally:
            admin.request(f"/projects/{project_id}/keys/{key['id']}", "DELETE")
        projects.append({"project_id": project_id, "name": name, "event_name": event_name, "events": len(events)})
    return projects


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-url", default=os.getenv("TELEMETRY_ADMIN_ORIGIN", "http://localhost:8080"))
    parser.add_argument("--ingestion-url", default=os.getenv("TELEMETRY_INGESTION_URL", "http://localhost:8081/v1/events"))
    parser.add_argument("--username", default=os.getenv("TELEMETRY_ADMIN_USERNAME", "admin"))
    parser.add_argument("--anchor", type=datetime.fromisoformat, help="Timezone-aware fixture start (defaults to five minutes ago)")
    parser.add_argument("--suffix", default="", help="Project name suffix for a fresh verification run")
    args = parser.parse_args()
    anchor = args.anchor or datetime.now(UTC) - timedelta(minutes=5)
    if anchor.tzinfo is None:
        parser.error("--anchor must include a timezone offset")
    password = os.getenv("TELEMETRY_ADMIN_PASSWORD") or getpass.getpass("Administrator password: ")
    admin = Admin(args.admin_url, args.username, password)
    try:
        print(json.dumps(generate(admin, args.ingestion_url, anchor, args.suffix), indent=2))
    finally:
        admin.request("/auth/logout", "POST")


if __name__ == "__main__":
    main()
