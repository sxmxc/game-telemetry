import asyncio
import logging
import re
import secrets
import sqlite3
from contextlib import asynccontextmanager
from ipaddress import ip_address
from typing import Annotated
from uuid import UUID

import httpx
from anyio import CapacityLimiter, WouldBlock
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException

from . import administration as db
from .config import INGESTION_PORT, Settings
from .ingestion import KEY, APIError, read_body, validate_batch
from .models import (
    Connections,
    EventBatch,
    Identity,
    Key,
    KeyInput,
    Login,
    NewKey,
    Project,
    ProjectInput,
    ProjectPatch,
    Receipt,
    System,
)
from .operations import (
    STORAGE_ERRORS,
    RateLimiter,
    check_clickhouse,
    check_http,
    check_sqlite,
    enrich_activity,
    log,
)
from .storage import ACTIVITY_DAYS, TelemetryStorage

VERSION = "0.1.0"
SESSION_COOKIE = "telemetry_session"
SESSION = re.compile(r"[A-Za-z0-9_-]{43}")
BEARER = HTTPBearer(auto_error=False)
INGESTION_ROUTES = {
    "/v1/events": {"POST"},
    "/health/live": {"GET"},
    "/health/ready": {"GET"},
}


def public_listener(scope) -> bool:
    address = scope.get("server")
    return bool(address and address[1] == INGESTION_PORT)


class RequestBoundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if public_listener(scope):
            methods = INGESTION_ROUTES.get(scope["path"])
            if methods is None:
                response = failure(APIError(404, "http_error", "Not found."))
                await response(scope, receive, send)
                return
            if scope["method"] not in methods:
                response = failure(APIError(405, "http_error", "Method not allowed.", headers={"Allow": ", ".join(sorted(methods))}))
                await response(scope, receive, send)
                return
        admin_route = scope["path"].startswith("/api/admin/")
        received = 0
        started = False
        completed = False

        async def bounded_receive():
            nonlocal received
            event = await receive()
            if admin_route and event["type"] == "http.request":
                received += len(event.get("body", b""))
                if received > 16_384:
                    raise HTTPException(413, "Administrative request exceeds 16384 bytes.")
            return event

        async def managed_send(event):
            nonlocal started, completed
            if event["type"] == "http.response.start":
                started = True
                if admin_route:
                    event["headers"].append((b"cache-control", b"no-store"))
            elif event["type"] == "http.response.body":
                completed = not event.get("more_body", False)
            await send(event)

        try:
            await self.app(scope, bounded_receive, managed_send)
        except Exception as error:
            # Exception messages from parsers or clients can contain request values.
            log(logging.ERROR, "unexpected_error", method=scope["method"], error=type(error).__name__)
            if not started:
                response = failure(APIError(500, "internal_error", "An unexpected server error occurred."))
                await response(scope, receive, managed_send)
            elif not completed:
                await send({"type": "http.response.body", "body": b"", "more_body": False})


def failure(error: APIError) -> JSONResponse:
    body = {"code": error.code, "message": error.message}
    if error.fields:
        body["fields"] = error.fields
    return JSONResponse({"error": body}, error.status, headers=error.headers)


def peer(request: Request, behind_proxy: bool) -> str:
    if behind_proxy and not public_listener(request.scope):
        try:
            return str(ip_address(request.headers.get("x-real-ip", "")))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"


def create_app(settings: Settings | None = None, storage: TelemetryStorage | None = None) -> FastAPI:
    settings = settings or Settings()
    storage = storage or TelemetryStorage(settings)
    path = settings.sqlite_path
    rates = RateLimiter()
    ingestion_slots = CapacityLimiter(settings.max_ingest_concurrency)
    login_slots = CapacityLimiter(2)
    max_age = settings.session_hours * 3600

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            await run_in_threadpool(db.initialize, settings)
        except (sqlite3.Error, ValueError, OSError) as error:
            log(logging.ERROR, "startup_configuration_failed", error=type(error).__name__)
            raise
        log(logging.INFO, "startup", version=VERSION)
        async with httpx.AsyncClient(timeout=settings.http_timeout, trust_env=False) as client:
            app.state.health_client = client
            yield
        storage.close()
        log(logging.INFO, "shutdown")

    app = FastAPI(title="Telemetry API", version=VERSION, lifespan=lifespan, redoc_url=None)
    app.add_middleware(RequestBoundary)
    admin = APIRouter(prefix="/api/admin", tags=["Administration"])

    @app.exception_handler(APIError)
    async def handle_api_error(_request: Request, error: APIError):
        return failure(error)

    @app.exception_handler(HTTPException)
    async def handle_http_error(_request: Request, error: HTTPException):
        return failure(APIError(error.status_code, "http_error", error.detail, headers=error.headers))

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_request: Request, error: RequestValidationError):
        allowed = {"username", "password", "name", "enabled", "label", "project_id", "key_id"}
        fields = [
            {"path": [part for part in item["loc"] if part in allowed], "message": item["msg"]}
            for item in error.errors()
        ]
        return failure(APIError(422, "validation_error", "Check the highlighted request fields.", fields=fields))

    @app.exception_handler(sqlite3.Error)
    async def handle_sqlite(request: Request, error: sqlite3.Error):
        log(logging.ERROR, "administrative_storage_failure", method=request.method, error=type(error).__name__)
        return failure(APIError(503, "sqlite_unavailable", "Administrative storage is temporarily unavailable."))

    def origin(request: Request) -> None:
        if request.headers.get("origin") != settings.admin_origin:
            raise APIError(403, "origin_denied", "Open the administration console at its configured URL.")

    def administrator(request: Request) -> Identity:
        token = request.cookies.get(SESSION_COOKIE, "")
        username = db.session_user(path, token) if SESSION.fullmatch(token) else None
        if username is None:
            raise APIError(401, "session_required", "Sign in to continue.")
        csrf = db.csrf_token(token)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin(request)
            supplied = request.headers.get("x-csrf-token", "").encode()
            if not secrets.compare_digest(csrf.encode(), supplied):
                raise APIError(403, "csrf_denied", "Refresh the page and retry this operation.")
        return Identity(username=username, csrf_token=csrf)

    Admin = Annotated[Identity, Depends(administrator)]

    @admin.post("/auth/login")
    async def sign_in(data: Login, request: Request, response: Response) -> Identity:
        origin(request)
        rates.check("login_total", "", settings.login_rate * 10)
        rates.check("login_ip", peer(request, settings.behind_proxy), settings.login_rate)
        try:
            login_slots.acquire_nowait()
        except WouldBlock:
            raise APIError(429, "login_busy", "Sign-in is busy. Try again shortly.", headers={"Retry-After": "1"}) from None
        try:
            token = await run_in_threadpool(db.login, path, data.username, data.password, max_age)
        finally:
            login_slots.release()
        if token is None:
            log(logging.WARNING, "authentication_failed", kind="administrator")
            raise APIError(401, "invalid_login", "The username or password is incorrect.")
        response.set_cookie(
            SESSION_COOKIE, token, httponly=True, secure=settings.secure_cookie,
            samesite="strict", max_age=max_age, path="/api/admin",
        )
        return Identity(username=data.username, csrf_token=db.csrf_token(token))

    @admin.get("/auth/me")
    def me(user: Admin) -> Identity:
        return user

    @admin.post("/auth/logout", status_code=204)
    def sign_out(request: Request, _user: Admin) -> Response:
        db.logout(path, request.cookies[SESSION_COOKIE])
        response = Response(status_code=204)
        response.delete_cookie(
            SESSION_COOKIE, path="/api/admin", httponly=True,
            secure=settings.secure_cookie, samesite="strict",
        )
        return response

    def require_project(result):
        if result is None:
            raise APIError(404, "project_missing", "Project not found.")
        return result

    def require_key(result):
        if result is None:
            raise APIError(404, "key_missing", "Ingestion key not found.")
        return result

    @admin.get("/projects", response_model=list[Project])
    def project_list(_user: Admin):
        return enrich_activity(db.projects(path), storage)

    @admin.post("/projects", status_code=201, response_model=Project)
    def project_create(data: ProjectInput, _user: Admin):
        return db.create_project(path, data.name)

    @admin.get("/projects/{project_id}", response_model=Project)
    def project_detail(project_id: UUID, _user: Admin):
        rows = db.projects(path, str(project_id))
        return enrich_activity(require_project(rows or None), storage)[0]

    @admin.patch("/projects/{project_id}", response_model=Project)
    def project_update(project_id: UUID, data: ProjectPatch, _user: Admin):
        return require_project(db.update_project(path, str(project_id), data.name, data.enabled))

    @admin.get("/projects/{project_id}/keys", response_model=list[Key])
    def key_list(project_id: UUID, _user: Admin):
        return require_project(db.keys(path, str(project_id)))

    @admin.post("/projects/{project_id}/keys", status_code=201, response_model=NewKey)
    def key_create(project_id: UUID, data: KeyInput, _user: Admin):
        return require_project(db.create_key(path, str(project_id), data.label))

    @admin.patch("/projects/{project_id}/keys/{key_id}", response_model=Key)
    def key_rename(project_id: UUID, key_id: UUID, data: KeyInput, _user: Admin):
        return require_key(db.change_key(path, str(project_id), str(key_id), data.label))

    @admin.delete("/projects/{project_id}/keys/{key_id}", status_code=204)
    def key_revoke(project_id: UUID, key_id: UUID, _user: Admin):
        require_key(db.change_key(path, str(project_id), str(key_id), None))

    @admin.get("/system")
    async def system(_user: Admin, request: Request) -> System:
        http = request.app.state.health_client
        sqlite, clickhouse, grafana, mcp = await asyncio.gather(
            run_in_threadpool(check_sqlite, settings),
            run_in_threadpool(check_clickhouse, storage),
            check_http(http, settings.grafana_health_url) if settings.grafana_url else asyncio.sleep(0, "unconfigured"),
            check_http(http, settings.mcp_health_url) if settings.mcp_url else asyncio.sleep(0, "disabled"),
        )
        return System(
            version=VERSION, retention_days=settings.retention_days,
            activity_window_days=min(ACTIVITY_DAYS, settings.retention_days),
            services={
                "api": "healthy", "sqlite": "healthy" if sqlite else "unavailable",
                "clickhouse": "healthy" if clickhouse else "unavailable", "grafana": grafana, "mcp": mcp,
            },
        )

    @admin.get("/connections")
    def connections(_user: Admin) -> Connections:
        return Connections(
            ingestion_url=settings.ingestion_url, grafana_url=settings.grafana_url or None,
            mcp_url=settings.mcp_url or None,
        )

    @app.get("/health/live", tags=["Health"])
    def live():
        return {"status": "alive"}

    @app.get("/health/ready", tags=["Health"])
    async def ready():
        sqlite, clickhouse = await asyncio.gather(
            run_in_threadpool(check_sqlite, settings), run_in_threadpool(check_clickhouse, storage),
        )
        return JSONResponse(
            {"status": "ready" if sqlite and clickhouse else "unavailable"},
            status_code=200 if sqlite and clickhouse else 503,
        )

    @app.post(
        "/v1/events", status_code=202, tags=["Ingestion"],
        summary="Persist a batch of project events",
        description="A successful response confirms synchronous storage. Retried event IDs are deduplicated for analysis.",
        responses={401: {"description": "Invalid ingestion credential"}, 408: {"description": "Body timeout"},
                   413: {"description": "Configured size limit exceeded"}, 422: {"description": "Invalid batch"},
                   429: {"description": "Rate or concurrency limit exceeded"},
                   503: {"description": "Persistence unavailable"}},
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/EventBatch"}},
        }}},
    )
    async def ingest(request: Request, credential: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)]) -> Receipt:
        rates.check("ingestion_ip", peer(request, settings.behind_proxy), settings.preauth_rate)
        try:
            ingestion_slots.acquire_nowait()
        except WouldBlock:
            raise APIError(429, "ingestion_busy", "Ingestion is busy. Try again shortly.", headers={"Retry-After": "1"}) from None
        try:
            token = credential.credentials if credential else ""
            project_id = await run_in_threadpool(db.authenticate_key, path, token) if KEY.fullmatch(token) else None
            if project_id is None:
                log(logging.WARNING, "authentication_failed", kind="ingestion")
                raise APIError(401, "invalid_key", "The ingestion credential is invalid.", headers={"WWW-Authenticate": "Bearer"})
            rates.check("project", project_id, settings.project_rate)
            media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "application/json" or request.headers.get("content-encoding", "identity") != "identity":
                raise APIError(415, "invalid_media_type", "Send an uncompressed application/json request body.")
            body = await read_body(request, settings.max_body_bytes, settings.body_timeout)
            events = await run_in_threadpool(validate_batch, body, settings)
            try:
                await run_in_threadpool(storage.insert, project_id, events)
            except STORAGE_ERRORS as error:
                log(logging.WARNING, "ingestion_persistence_failed", error=type(error).__name__, batch_size=len(events))
                raise APIError(503, "storage_unavailable", "Telemetry storage is unavailable. Retry with the same event IDs.") from None
            return Receipt(accepted=len(events))
        finally:
            ingestion_slots.release()

    app.include_router(admin)

    def schema() -> dict:
        if app.openapi_schema is None:
            app.openapi_schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            model = EventBatch.model_json_schema(ref_template="#/components/schemas/{model}")
            schemas = app.openapi_schema.setdefault("components", {}).setdefault("schemas", {})
            schemas.update(model.pop("$defs", {}))
            schemas["EventBatch"] = model
        return app.openapi_schema

    app.openapi = schema
    return app


app = create_app()
