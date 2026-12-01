# Working in this repository

## Responsibility boundaries

- Keep the platform source agnostic. Producers own instrumentation and the meaning of their events. Adding a project, event name, or property needs no infrastructure change.
- FastAPI owns project and credential administration and event ingestion. SQLite holds administrative state. ClickHouse holds telemetry.
- React uses the administrative API for the operator workbench. Grafana owns visualization and analysis. The optional MCP server provides read-only analytical access.
- Keep ingestion independent of the web UI, Grafana, and MCP. Keep provisioned dashboards generic and keep MCP tools free of producer-specific schemas or semantics.
- Prefer native capabilities of the existing stack and proportionate changes. Add infrastructure or abstractions only to meet a concrete requirement.

## Development commands

Run from the repository root unless indicated. The [README](README.md#development-and-tests) covers settings and prerequisites.

| Task | Command |
| --- | --- |
| Start the core stack | `docker compose up -d --build --wait` |
| Rebuild the API during development | `docker compose up -d --build api` |
| Install backend and frontend dependencies | `(cd api && uv sync --locked)` and `(cd web && npm ci)` |
| Run Vite against the stack | Set the stack's `TELEMETRY_ADMIN_ORIGIN` to `http://localhost:5173`, then run `(cd web && TELEMETRY_API_TARGET=http://127.0.0.1:8080 npm run dev -- --strictPort)` |
| Run unit tests | `(cd api && uv run pytest -m 'not integration')` and `(cd web && npm test)` |
| Type-check and build the frontend | `(cd web && npm run build)` |
| Run live integration tests | `(cd api && TELEMETRY_RUN_INTEGRATION=1 uv run pytest -m integration)` |
| Run Playwright | `(cd web && npx playwright install chromium --only-shell && npm run e2e)` |
| Generate synthetic telemetry | `python3 scripts/generate_test_data.py` |
| Regenerate provisioned dashboards | `python3 scripts/build_dashboards.py` |

Live tests and fixture generation require a running stack. Use the [disposable setup](README.md#live-tests), including credentials, the MCP account, and matching endpoint URLs. Use a test stack for restart and outage checks.

For API schema changes, export `/openapi.json` to a local file from the running API and run `(cd web && npm run gen:api -- /tmp/telemetry-openapi.json -o src/api/schema.ts)` when the file is saved at that path. Use the checked-in dependency locks. The repository has no dedicated lint or format command.

## API and analytical invariants

- Preserve compatibility with `/v1/events` where practical. Resolve the project using the key. Treat envelope fields and properties as producer-supplied data.
- Preserve native JSON property types and nested values. Keep upload and validation limits, whole-batch validation, and synchronous acknowledgement after a successful insert.
- Scope event identity to `(project_id, event_id)`. Keep duplicate deliveries from inflating analytics. Read from `telemetry.events`, which chooses the earliest retained ingestion timestamp and uses the canonical payload hash to break ties.
- Keep Grafana and MCP on their read-only analytical view. The raw ingest table and activity view have separate consumers. Project filters scope analytics without granting access.
- Import bundled ClickHouse server dashboards into the dedicated Grafana operations organization. Keep their system-table grants on the monitoring account.
- Count only present optional identifiers in distinct-player, session, and run metrics. Exclude missing, null, boolean, and string values from numeric samples. Use valid typed scalar observations as the outcome denominator and preserve typed matching.
- Add tracked SQLite or ClickHouse migrations for schema changes. Keep applied migrations immutable.
- Preserve the dedicated ingestion listener's route allowlist, admin origin and CSRF checks, secure cookies under HTTPS, and one-time key disclosure. Keep credentials and payloads out of logs.

## Frontend

- Keep the UI compact and operational. Use consistent typography and spacing, restrained corner radii, accessible interactions, and the existing light and dark themes. Use existing shadcn/ui conventions, Radix primitives, and design tokens. Keep interface copy concise.
- Use TanStack Query for server state and React state for local interactions. Cover initial loading, empty results, errors, and pending mutations. Preserve data during background refetches, use layout-appropriate skeletons, and keep mutation indicators local.
- Use existing layout and component patterns. Keep analytics views in Grafana and avoid ornamental cards, large metric tiles, decorative effects, and marketing copy.

## Verification and documentation

- For ingestion changes, verify validation, persistence, and retry behavior. For authentication changes, exercise authorization and failure paths.
- Verify analytical and dashboard changes against deterministic synthetic telemetry in ClickHouse. Use fixtures with different event and property shapes to exercise source independence.
- Exercise frontend changes in a browser and inspect screenshots for meaningful visual changes. For deployment changes, verify service startup, health, and the affected routes.
- Report verification only for checks that ran successfully.
- Update the README for changes to public behavior, settings, API usage, deployment, or commands. Update this file for durable workflow or constraint changes. Replace obsolete instructions as part of the change.
