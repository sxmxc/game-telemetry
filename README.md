# Telemetry

Telemetry is a self-hosted, source-agnostic platform for collecting and analyzing structured events. It supports gameplay analysis, game balancing, and playtesting. Any producer that can send HTTP JSON can submit events.

- Manage projects, activity, and ingestion keys in a web UI.
- Submit authenticated event batches with arbitrary JSON properties.
- Explore deduplicated events in six Grafana dashboards.
- Query telemetry through the optional read-only ClickHouse MCP server.

## Architecture

```mermaid
flowchart LR
    Producer[Telemetry producer] -->|Event batches| API[FastAPI]
    Admin[React admin UI] -->|Administrative API| API
    API -->|Projects, keys, and sessions| SQLite[(SQLite)]
    API -->|Events and activity| ClickHouse[(ClickHouse)]
    Grafana -->|Dashboard queries| ClickHouse
    MCP[Optional MCP server] -->|Read-only queries| ClickHouse
```

Nginx serves the React UI and proxies its API calls. Producers can submit events through the API's dedicated listener while the UI, Grafana, and MCP are offline.

## Quick start

Use Docker with Compose v2.30 or newer. The first deployment needs access to container and package registries and the Grafana plugin catalog. The examples use a Bash-compatible shell, OpenSSL, curl, and `uuidgen`.

Create the configuration from the repository root.

```bash
umask 077
cp .env.example .env
```

Fill the seven core password fields in `.env` with distinct values from `openssl rand -hex 24`. The [configuration table](#configuration) lists the required settings. Compose creates the data volumes and initializes the databases and Grafana provisioning.

```bash
docker compose up -d --build --wait
curl -fsS http://localhost:8081/health/ready
```

| Service | Default address | Initial login |
| --- | --- | --- |
| Web UI | [localhost:8080](http://localhost:8080) | `TELEMETRY_ADMIN_USERNAME` (default `admin`) and `TELEMETRY_ADMIN_PASSWORD` |
| Grafana | [localhost:3000](http://localhost:3000) | `admin` and `TELEMETRY_GRAFANA_ADMIN_PASSWORD` |
| Ingestion | `http://localhost:8081/v1/events` | Project ingestion key |

The passwords bootstrap the administrator accounts on their first start. Use the exact configured admin origin in your browser.

## Send your first event

1. Sign in to the web UI. Under **Projects**, select **Create project** and name it **Telemetry demo**.
2. Open the project and select **Generate key**. Give it a label and save the key when it appears. The UI shows the full key once.
3. Run the example below and enter the key when prompted. Expect HTTP `202` and `{"accepted":1}`.

```bash
read -rsp 'Ingestion key: ' TELEMETRY_INGESTION_KEY
printf '\n'
payload=$(cat <<JSON
{
  "events": [
    {
      "event_id": "$(uuidgen)",
      "event_name": "sample.completed",
      "timestamp": "$(date -u +%FT%TZ)",
      "version": "1.0",
      "properties": {"duration_ms": 42.5, "completed": true, "tags": ["demo"]}
    }
  ]
}
JSON
)
curl --fail-with-body http://localhost:8081/v1/events \
  -H "Authorization: Bearer ${TELEMETRY_INGESTION_KEY}" \
  -H 'Content-Type: application/json' \
  --data-binary "$payload"
```

4. Sign in to Grafana and open **Dashboards → Telemetry → Event Explorer**. Select the project by its ID from the web UI, then select `sample.completed`. Use a time range that includes the event.

## Ingestion API

Send UTF-8, uncompressed JSON to `POST /v1/events` with a project-scoped Bearer key. The server derives the project from the key and assigns its own UTC ingestion timestamp. Request objects require unique keys. Unknown envelope fields, including a supplied project ID, are validation errors. See the [generated API documentation](http://localhost:8080/docs) for the full schema.

| Event field | Contract |
| --- | --- |
| `event_id` | Required client-generated UUID. Identity is scoped to the authenticated project. |
| `event_name` | Required nonblank string of up to 256 characters. |
| `timestamp` | Required RFC 3339 timestamp with an explicit offset and up to six fractional digits. UTC years 1900–2299 are supported. |
| `player_id`, `session_id`, `run_id` | Optional opaque strings. |
| `version`, `balance_revision`, `platform`, `environment`, `source` | Optional producer-reported strings. |
| `properties` | Optional object, defaulting to `{}`. Values can be nested objects, arrays, strings, signed 64-bit integers, finite binary64 floats, booleans, or null. |

Optional string fields accept null or a nonempty string of up to 256 characters. A request contains an `events` array. Defaults allow 1–250 events, a 1 MiB body, and 32 KiB per event measured as compact escaped JSON. Property trees are limited to depth 12 and 1,000 nodes per event. The API validates the complete batch before inserting it.

| Status | Meaning |
| --- | --- |
| `202` | ClickHouse completed the synchronous insert with fsync. `accepted` counts submitted rows, including retries. |
| `401` | Missing, invalid, or revoked key, or a disabled project. |
| `408`, `413` | Upload timeout or request, batch, or event size limit. |
| `415`, `422` | Unsupported media type or encoding, or invalid JSON or event data. |
| `429` | Rate or concurrency limit. Respect `Retry-After`. |
| `503` | Storage unavailable. Retry with the original IDs and payloads. |

Reuse the same IDs and payloads after an ambiguous network failure. The analytical view `telemetry.events` selects one complete row per project and event ID. The earliest retained server ingestion timestamp wins, with the canonical event's SHA-256 hash breaking timestamp ties. Delivery attempts can consume storage until they expire. If the winning delivery expires while a conflicting retry remains, the retry can become visible.

## Grafana

The **Telemetry** folder contains six provisioned dashboards.

| Dashboard | Use |
| --- | --- |
| Telemetry Overview | Event volume, identified actors, sessions and runs, and envelope breakdowns. |
| Event Explorer | Event and property discovery, value distributions, and recent payloads. |
| Numeric Analysis | Valid sample counts, numeric summaries, percentiles, and grouped distributions. |
| Outcome Analysis | Typed scalar matching and rates over valid observations. |
| Run and Session Explorer | Timelines for a selected run or session. |
| Revision Comparison | Compare volume, sample sizes, and numeric summaries across versions and balance revisions. |

Project IDs, event names, and top-level property keys appear in selectors as matching events arrive. Set the time range and project before selecting an event or property. Most selectors cap lists at 150 observed values. Numeric panels exclude missing and invalid samples. Outcome matching preserves JSON types. To add application-specific dashboards, import them into Grafana with separate UIDs. The Grafana volume persists those dashboards.

Compose creates the **ClickHouse Operations** Grafana organization, configures a dedicated read-only datasource, and imports four dashboards directly from the installed ClickHouse plugin. Switch organizations from the Grafana profile menu and open **Dashboards → ClickHouse Monitoring**. The folder contains Advanced ClickHouse Monitoring, Query Analysis, Data Analysis, and Cluster Analysis. Restrict organization membership to operators who may see SQL statement text and infrastructure metadata. Replication panels only populate when the server has replicated tables.

For an existing deployment, add `TELEMETRY_MONITOR_DB_PASSWORD` to `.env` with a new value from `openssl rand -hex 24`. Run `docker compose down` and then `docker compose up -d --build --wait` to configure monitoring while preserving the named volumes. The startup job authenticates as Grafana's `admin` using `TELEMETRY_GRAFANA_ADMIN_PASSWORD`. Keep that value in sync if you change the admin password in Grafana.

## MCP

Set `TELEMETRY_MCP_DB_PASSWORD` and `TELEMETRY_MCP_TOKEN` to distinct random secrets and set `TELEMETRY_MCP_URL=http://localhost:8000/mcp` in `.env`. Then start the profile.

```bash
docker compose --profile mcp up -d --build --wait
```

The profile serves Streamable HTTP with Bearer authentication. The **Connections** page displays the URL and a client configuration example. A FastMCP client can use the JSON below with the token supplied at deployment.

```json
{
  "mcpServers": {
    "telemetry": {
      "transport": "http",
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer <MCP_TOKEN>"}
    }
  }
}
```

Keep the token in private client settings. MCP binds to loopback by default. For a TLS proxy on another machine, set `TELEMETRY_MCP_BIND` to a reachable private IP on the Docker host and forward HTTP to the published MCP port. Set `TELEMETRY_MCP_URL` to the client-facing HTTPS URL ending in `/mcp` and include the Host values the proxy forwards in `TELEMETRY_MCP_ALLOWED_HOSTS`. Use `list_databases` and `list_tables` for discovery and `run_query` to read `telemetry.events`. Scope queries by project and time range. The ClickHouse account enforces read-only access with limits on execution time, memory, reads, and result sizes. [FastMCP client](https://gofastmcp.com/docs/clients/client) · [ClickHouse MCP server](https://github.com/ClickHouse/mcp-clickhouse/tree/v0.8.0)

## Configuration

[.env.example](.env.example) lists supported Compose settings. Generate a separate secret for each password.

| Setting | Requirement or default |
| --- | --- |
| `TELEMETRY_ADMIN_PASSWORD`, `TELEMETRY_GRAFANA_ADMIN_PASSWORD` | Required bootstrap passwords. A new web UI administrator password must be at least 14 characters. |
| `TELEMETRY_SCHEMA_PASSWORD`, `TELEMETRY_WRITER_PASSWORD`, `TELEMETRY_ACTIVITY_PASSWORD`, `TELEMETRY_GRAFANA_DB_PASSWORD` | Required ClickHouse credentials for setup, writes, activity, and Grafana respectively. |
| `TELEMETRY_MONITOR_DB_PASSWORD` | Required ClickHouse password for Grafana system monitoring. |
| `TELEMETRY_ADMIN_USERNAME`, `TELEMETRY_SESSION_HOURS` | `admin` and 12 hours. |
| `TELEMETRY_ADMIN_BIND`, `TELEMETRY_INGEST_BIND`, `TELEMETRY_GRAFANA_BIND` | Each defaults to `127.0.0.1`. The respective `*_PORT` settings default to 8080, 8081, and 3000. |
| `TELEMETRY_ADMIN_ORIGIN`, `TELEMETRY_INGESTION_URL`, `TELEMETRY_GRAFANA_URL` | The client-facing URLs. The admin origin contains just the scheme, host, and optional port. The ingestion URL includes `/v1/events`. |
| `TELEMETRY_ALLOW_HTTP_ADMIN`, `TELEMETRY_GRAFANA_COOKIE_SECURE` | Both default to `false`. Allow HTTP on a network admin hostname only when opting in on a trusted private LAN. Enable the Grafana flag when clients use HTTPS. |
| `TELEMETRY_RETENTION_DAYS` | 90 days. Accepts 1–3,650. |
| `TELEMETRY_MAX_BATCH_EVENTS`, `TELEMETRY_MAX_BODY_BYTES`, `TELEMETRY_MAX_EVENT_BYTES` | Override the [ingestion batch and byte limits](#ingestion-api). |
| `TELEMETRY_MAX_PROPERTY_DEPTH`, `TELEMETRY_MAX_PROPERTY_NODES` | Override the [property tree limits](#ingestion-api). |
| `TELEMETRY_MAX_INGEST_CONCURRENCY`, `TELEMETRY_BODY_TIMEOUT`, `TELEMETRY_HTTP_TIMEOUT` | Defaults to 8 concurrent ingestion requests, 10 seconds to receive a body, and a 5-second HTTP dependency timeout. |
| `TELEMETRY_PREAUTH_RATE`, `TELEMETRY_PROJECT_RATE`, `TELEMETRY_LOGIN_RATE` | Per-minute defaults of 300 per connecting IP before authentication, 600 per project, and 10 login attempts per IP. |
| `TELEMETRY_MCP_DB_PASSWORD`, `TELEMETRY_MCP_TOKEN` | Required for MCP. `TELEMETRY_MCP_BIND` and `TELEMETRY_MCP_PORT` default to `127.0.0.1` and 8000. Set the advertised URL and any custom Host allowlist for the profile. |

Writer, activity, Grafana database, monitoring, and MCP database passwords must contain at least 24 characters.

For upstream TLS termination, set all three client-facing URLs to their HTTPS values. Use `TELEMETRY_ALLOW_HTTP_ADMIN=false` and `TELEMETRY_GRAFANA_COOKIE_SECURE=true`. Point the proxy at the Docker host over HTTP on the configured ports. A separate proxy machine needs reachable host bindings, such as the Docker host's private IP. Ingestion supports `TELEMETRY_INGEST_BIND=0.0.0.0` for all IPv4 interfaces. Forward the ingestion hostname to the dedicated ingestion port, which permits only event submission and health probes. Run `docker compose up -d` to apply settings.

## Operations

- **Service lifecycle.** Use `docker compose stop` to stop services while keeping volumes. To update, back up the stack, update the checkout, and run `docker compose up -d --build --wait`. Use the same project name and active profiles for both commands. Inspect startup with `docker compose ps` and `docker compose logs`. On the ingestion listener, `/health/live` checks the API and `/health/ready` checks its SQLite and ClickHouse dependencies.
- **Projects and keys.** To rotate a key, generate a replacement, move producers to it, and revoke the old key. Disabling a project blocks new ingestion across its keys. Its stored events remain subject to retention.
- **Backup and restore.** Stop the stack before snapshotting `sqlite-data`, `clickhouse-data`, and `grafana-data` together. Keep the Compose configuration and secrets separately. Restore files and ownership into the corresponding volumes of an isolated Compose project before starting it. Verify readiness, project access, and Grafana data before switching traffic. [Docker volume backup and restore](https://docs.docker.com/engine/storage/volumes/#back-up-restore-or-migrate-data-volumes)
- **Retention and migrations.** Retention uses server ingestion time. The analytical view hides expired deliveries immediately, and ClickHouse reclaims storage during background merges. Change `TELEMETRY_RETENTION_DAYS` and rerun Compose to update retention. Startup applies numbered SQLite and ClickHouse migrations. Back up the volumes before updating the schema.

## Development and tests

Use Python 3.12–3.14 with uv and Node.js 24 with npm. These commands install locked dependencies and run the local checks.

```bash
(cd api && uv sync --locked && uv run pytest -m 'not integration')
(cd web && npm ci && npm test && npm run build)
```

The frontend build includes TypeScript checking. The repository has no dedicated lint or format command.

For backend development, rebuild the running development stack's `api` service with `docker compose up -d --build api`, using that stack's Compose settings. To run the API from source, use `(cd api && uv run python -m app.server)` with a bootstrap admin password and a reachable, provisioned ClickHouse instance. Set its address with `TELEMETRY_CLICKHOUSE_HOST` and `TELEMETRY_CLICKHOUSE_PORT` and supply the writer and activity passwords. The source server uses ports 8000 and 8001.

### Live tests

Copy `.env.example` to `.env.test` and fill in the core and MCP secrets. Set `TELEMETRY_MCP_URL` and choose unused host ports with matching URLs if another stack is running. Use a disposable project because these tests create projects and write events. Run the commands below from the repository root.

```bash
docker compose --env-file .env.test -p telemetry-test --profile mcp up -d --build --wait
set -a
. ./.env.test
set +a
export TELEMETRY_TEST_COMPOSE='docker compose --env-file .env.test -p telemetry-test'
(cd web && npx playwright install chromium --only-shell && npm run e2e)
(cd api && TELEMETRY_RUN_INTEGRATION=1 uv run pytest -m integration)
```

Set `TELEMETRY_TEST_RESTART=1` to include restart and outage tests. Set `TELEMETRY_E2E_EMPTY=1` before Playwright on a fresh database to capture the empty state. Set `TELEMETRY_E2E_SOURCE=1` for integration checks of the event submitted by Playwright. Playwright saves screenshots in `qa-artifacts/` and masks the revealed ingestion key.

Generate sample data in a test stack with `python3 scripts/generate_test_data.py`. The script prompts for the admin password if it is absent from the environment. Use `--help` for alternate URLs, a fixed time anchor, or a project suffix.

### Frontend development

Use the disposable stack above. Set the API's admin origin to Vite's URL and start Vite with the stack's Nginx listener as its proxy target.

```bash
TELEMETRY_ADMIN_ORIGIN=http://localhost:5173 \
  docker compose --env-file .env.test -p telemetry-test up -d --wait api
(cd web && TELEMETRY_API_TARGET=http://127.0.0.1:8080 npm run dev -- --strictPort)
```

Open `http://localhost:5173`. Use your development stack's web port in `TELEMETRY_API_TARGET`. After the dev session, rerun the Compose command without the temporary origin override.

After changing the API schema, regenerate the frontend types from the running stack's `/openapi.json`. Regenerate the provisioned Grafana JSON after editing its generator.

```bash
curl -fsS "${TELEMETRY_ADMIN_ORIGIN:-http://localhost:8080}/openapi.json" -o /tmp/telemetry-openapi.json
(cd web && npm run gen:api -- /tmp/telemetry-openapi.json -o src/api/schema.ts)
python3 scripts/build_dashboards.py
```

## Security and limitations

- Client-distributed ingestion keys are extractable. Treat events, identifiers, and properties as producer-supplied observations.
- Event analytics readers in Grafana and MCP can query every project. Project filters organize analysis. Give analytical access to trusted operators and treat event content as untrusted data in agent queries.
- The deployment runs one ClickHouse node and one API process. The API rate limits use in-memory fixed windows. Producers behind a shared proxy IP share its preauthentication quota. Query-time deduplication adds work for broad scans and retry-heavy workloads.
- Default bindings are loopback. Use TLS for remote clients and limit backend port access to the intended network. SQLite and ClickHouse have no published ports.
