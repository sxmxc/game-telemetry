import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import time
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .config import Settings

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
PROJECTS = """
SELECT p.*, (SELECT count(*) FROM ingestion_keys k
    WHERE k.project_id = p.id AND k.revoked_at IS NULL) AS active_keys
FROM projects p
"""
KEY_FIELDS = "id, project_id, label, prefix, created_at, revoked_at"


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def csrf_token(session: str) -> str:
    return hmac.digest(session.encode("ascii"), b"telemetry-admin-csrf", "sha256").hex()


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    # mode=rw prevents a readiness probe or request from creating an empty database.
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=3)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


def initialize(settings: Settings) -> None:
    path = settings.sqlite_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        migrations = sorted(MIGRATIONS.glob("[0-9]*_*.sql"))
        for migration in migrations:
            version = int(migration.name.partition("_")[0])
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("PRAGMA user_version").fetchone()[0]
            if current < version:
                # Execute statements inside the existing transaction. executescript commits it.
                statement = ""
                for line in migration.read_text().splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        db.execute(statement)
                        statement = ""
                if statement.strip():
                    raise RuntimeError(f"Incomplete SQLite migration {version}")
                db.execute(f"PRAGMA user_version = {version}")
            db.commit()
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT id FROM administrator").fetchone() is None:
            if len(settings.admin_password) < 14 or not settings.admin_username.strip():
                raise ValueError("Set an administrator username and a bootstrap password of at least 14 characters")
            db.execute(
                "INSERT INTO administrator VALUES (1, ?, ?)",
                (settings.admin_username, PASSWORDS.hash(settings.admin_password)),
            )
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time()),))


def ready(path: Path) -> bool:
    with connect(path) as db:
        return db.execute(
            "SELECT 1 FROM ingestion_keys JOIN projects ON ingestion_keys.project_id = projects.id LIMIT 1"
        ).description is not None


def login(path: Path, username: str, password: str, max_age: int) -> str | None:
    with connect(path) as db:
        admin = db.execute("SELECT username, password_hash FROM administrator WHERE id = 1").fetchone()
        try:
            PASSWORDS.verify(admin["password_hash"], password)
        except VerifyMismatchError:
            return None
        if not hmac.compare_digest(admin["username"].encode(), username.encode()):
            return None
        if PASSWORDS.check_needs_rehash(admin["password_hash"]):
            db.execute("UPDATE administrator SET password_hash = ? WHERE id = 1", (PASSWORDS.hash(password),))
        token = secrets.token_urlsafe(32)
        now = int(time())
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute("INSERT INTO sessions VALUES (?, ?)", (digest(token), now + max_age))
        return token


def session_user(path: Path, token: str) -> str | None:
    with connect(path) as db:
        row = db.execute(
            "SELECT username FROM administrator WHERE id = 1 AND EXISTS "
            "(SELECT 1 FROM sessions WHERE digest = ? AND expires_at > ?)",
            (digest(token), int(time())),
        ).fetchone()
        return row["username"] if row else None


def logout(path: Path, token: str) -> None:
    with connect(path) as db:
        db.execute("DELETE FROM sessions WHERE digest = ?", (digest(token),))


def authenticate_key(path: Path, token: str) -> str | None:
    token_digest = digest(token)
    with connect(path) as db:
        row = db.execute(
            """SELECT k.project_id, k.digest FROM ingestion_keys k JOIN projects p ON p.id = k.project_id
            WHERE k.digest = ? AND k.revoked_at IS NULL AND p.enabled = 1""",
            (token_digest,),
        ).fetchone()
        return row["project_id"] if row and hmac.compare_digest(row["digest"], token_digest) else None


def projects(path: Path, project_id: str | None = None) -> list[dict]:
    with connect(path) as db:
        if project_id is None:
            rows = db.execute(PROJECTS + " ORDER BY p.name COLLATE NOCASE, p.id").fetchall()
        else:
            rows = db.execute(PROJECTS + " WHERE p.id = ?", (project_id,)).fetchall()
        return [dict(row) for row in rows]


def create_project(path: Path, name: str) -> dict:
    project_id = str(uuid4())
    now = timestamp()
    with connect(path) as db:
        db.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project_id, name, now, now),
        )
        return dict(db.execute(PROJECTS + " WHERE p.id = ?", (project_id,)).fetchone())


def update_project(path: Path, project_id: str, name: str | None, enabled: bool | None) -> dict | None:
    with connect(path) as db:
        db.execute(
            "UPDATE projects SET name = coalesce(?, name), enabled = coalesce(?, enabled), "
            "updated_at = ? WHERE id = ?",
            (name, enabled, timestamp(), project_id),
        )
        row = db.execute(PROJECTS + " WHERE p.id = ?", (project_id,)).fetchone()
        return dict(row) if row else None


def keys(path: Path, project_id: str) -> list[dict] | None:
    with connect(path) as db:
        if db.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
            return None
        return [
            dict(row) for row in db.execute(
                f"SELECT {KEY_FIELDS} FROM ingestion_keys WHERE project_id = ? ORDER BY created_at DESC, id",
                (project_id,),
            )
        ]


def create_key(path: Path, project_id: str, label: str) -> dict | None:
    token = "tlm_" + secrets.token_urlsafe(32)
    key_id = str(uuid4())
    with connect(path) as db:
        row = db.execute(
            f"""INSERT INTO ingestion_keys (id, project_id, label, digest, prefix, created_at)
            SELECT ?, id, ?, ?, ?, ? FROM projects WHERE id = ? RETURNING {KEY_FIELDS}""",
            (key_id, label, digest(token), token[:12], timestamp(), project_id),
        ).fetchone()
        return {**dict(row), "secret": token} if row else None


def change_key(path: Path, project_id: str, key_id: str, label: str | None) -> dict | None:
    clause = "label = ?" if label is not None else "revoked_at = coalesce(revoked_at, ?)"
    value = label if label is not None else timestamp()
    with connect(path) as db:
        row = db.execute(
            f"UPDATE ingestion_keys SET {clause} WHERE project_id = ? AND id = ? RETURNING {KEY_FIELDS}",
            (value, project_id, key_id),
        ).fetchone()
        return dict(row) if row else None
