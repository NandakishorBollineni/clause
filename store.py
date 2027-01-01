"""Case storage: one interface, two backends.

Local runs and tests use SQLite. The deployed app uses Postgres, whose URL Vercel
injects as DATABASE_URL once a store is attached to the project.

A case is a row keyed by an opaque session id kept in a cookie. Two visitors never
share facts, and a redeploy does not wipe anyone's case. Every mutation is also
written to an append-only event log, so a case can be explained after the fact.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine.model import FactSet

DEFAULT_SQLITE = "var/cases.db"


def default_sqlite_path() -> str:
    """Where a SQLite fallback may live.

    A deployed serverless function gets a read-only working directory, so the local
    default would fail at import and take every route down with it. On Vercel the
    fallback goes to the one writable place there is, /tmp: it works for the life of
    the instance, and DATABASE_URL is what makes it durable.
    """
    explicit = os.environ.get("CLAUSE_SQLITE")
    if explicit:
        return explicit
    if os.environ.get("VERCEL") or not os.access(os.getcwd(), os.W_OK):
        return str(Path(tempfile.gettempdir()) / "clause-cases.db")
    return DEFAULT_SQLITE


class StoreError(RuntimeError):
    """The case store could not be reached, read or written."""


def new_case_id() -> str:
    """An opaque 192-bit id. Guessing one is not a practical way to reach a case."""
    return secrets.token_urlsafe(24)


def scrub(text: str) -> str:
    """Never let a connection string reach a page, a log line or a report."""
    return re.sub(r"postgres(?:ql)?://[^\s\"']+", "postgresql://[redacted]", text)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump_facts(facts: FactSet) -> str:
    return json.dumps(facts.snapshot(), ensure_ascii=False)


def load_facts(raw: str | dict) -> FactSet:
    data = json.loads(raw) if isinstance(raw, str) else raw
    return FactSet.from_snapshot(data)


class Store:
    """Case persistence. Implementations are safe to call from request handlers."""

    def load(self, case_id: str) -> FactSet | None:
        raise NotImplementedError

    def save(self, case_id: str, facts: FactSet) -> None:
        raise NotImplementedError

    def drop(self, case_id: str) -> None:
        raise NotImplementedError

    def log(self, case_id: str, kind: str, detail: dict[str, Any] | None = None) -> None:
        raise NotImplementedError

    def events(self, case_id: str, limit: int = 20) -> list[dict[str, Any]]:
        raise NotImplementedError

    def healthy(self) -> bool:
        raise NotImplementedError

    def backend(self) -> str:
        raise NotImplementedError

    def probe(self) -> str | None:
        """None when the store answers, else a short scrubbed reason it does not."""
        return None


class SQLiteStore(Store):
    """Local development and tests. One file, WAL mode, one writer at a time."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path or default_sqlite_path())
        parent = Path(self.path).parent
        if str(parent) not in ("", "."):
            try:
                parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.path = str(Path(tempfile.gettempdir()) / "clause-cases.db")
        self._lock = threading.Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=8000")
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS cases (
                       case_id TEXT PRIMARY KEY,
                       facts TEXT NOT NULL,
                       created_at TEXT NOT NULL,
                       updated_at TEXT NOT NULL)"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS case_events (
                       event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                       case_id TEXT NOT NULL,
                       kind TEXT NOT NULL,
                       detail TEXT NOT NULL,
                       created_at TEXT NOT NULL)"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS case_events_case ON case_events(case_id, event_id)"
            )

    def load(self, case_id: str) -> FactSet | None:
        try:
            with self._lock, self._connect() as conn:
                row = conn.execute(
                    "SELECT facts FROM cases WHERE case_id = ?", (case_id,)
                ).fetchone()
        except sqlite3.Error as exc:  # pragma: no cover - exercised by fault injection
            raise StoreError(str(exc)) from exc
        return load_facts(row[0]) if row else None

    def save(self, case_id: str, facts: FactSet) -> None:
        now = utc_now()
        payload = dump_facts(facts)
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    """INSERT INTO cases (case_id, facts, created_at, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(case_id) DO UPDATE SET facts = excluded.facts,
                                                          updated_at = excluded.updated_at""",
                    (case_id, payload, now, now),
                )
        except sqlite3.Error as exc:  # pragma: no cover
            raise StoreError(str(exc)) from exc

    def drop(self, case_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))

    def log(self, case_id: str, kind: str, detail: dict[str, Any] | None = None) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO case_events (case_id, kind, detail, created_at) VALUES (?, ?, ?, ?)",
                (case_id, kind, json.dumps(detail or {}, ensure_ascii=False), utc_now()),
            )

    def events(self, case_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """SELECT kind, detail, created_at FROM case_events
                   WHERE case_id = ? ORDER BY event_id DESC LIMIT ?""",
                (case_id, limit),
            ).fetchall()
        return [
            {"kind": kind, "detail": json.loads(detail), "at": created_at}
            for kind, detail, created_at in rows
        ]

    def healthy(self) -> bool:
        try:
            with self._lock, self._connect() as conn:
                conn.execute("SELECT 1 FROM cases LIMIT 1")
            return True
        except sqlite3.Error:
            return False

    def backend(self) -> str:
        return "sqlite"

    def probe(self) -> str | None:
        try:
            with self._lock, self._connect() as conn:
                conn.execute("SELECT 1 FROM cases LIMIT 1")
            return None
        except sqlite3.Error as exc:
            return f"sqlite: {exc}"


class PostgresStore(Store):
    """The deployed store. Neon through Vercel, reached over the pooled URL."""

    def __init__(self, url: str) -> None:
        # Constructing the store must never touch the network: on a serverless host
        # the store is built at import time, and an unreachable database there would
        # take down every route instead of degrading one.
        self.url = url
        self._schema_ready = False

    def _connect(self):
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - deploy-time misconfiguration
            raise StoreError("psycopg is not installed; the case store cannot start") from exc
        try:
            return psycopg.connect(self.url, connect_timeout=10)
        except Exception as exc:  # pragma: no cover - network/credential failure
            raise StoreError(str(exc)) from exc

    def _ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """CREATE TABLE IF NOT EXISTS cases (
                           case_id TEXT PRIMARY KEY,
                           facts JSONB NOT NULL,
                           created_at TIMESTAMPTZ NOT NULL,
                           updated_at TIMESTAMPTZ NOT NULL)"""
                )
                cur.execute(
                    """CREATE TABLE IF NOT EXISTS case_events (
                           event_id BIGSERIAL PRIMARY KEY,
                           case_id TEXT NOT NULL,
                           kind TEXT NOT NULL,
                           detail JSONB NOT NULL,
                           created_at TIMESTAMPTZ NOT NULL)"""
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS case_events_case ON case_events(case_id, event_id)"
                )
            conn.commit()
        self._schema_ready = True

    def load(self, case_id: str) -> FactSet | None:
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT facts FROM cases WHERE case_id = %s", (case_id,))
                row = cur.fetchone()
        if not row:
            return None
        raw = row[0]
        return load_facts(raw if isinstance(raw, str) else json.dumps(raw))

    def save(self, case_id: str, facts: FactSet) -> None:
        self._ensure_schema()
        now = utc_now()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO cases (case_id, facts, created_at, updated_at)
                       VALUES (%s, %s::jsonb, %s, %s)
                       ON CONFLICT (case_id) DO UPDATE SET facts = EXCLUDED.facts,
                                                           updated_at = EXCLUDED.updated_at""",
                    (case_id, dump_facts(facts), now, now),
                )
            conn.commit()

    def drop(self, case_id: str) -> None:
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM cases WHERE case_id = %s", (case_id,))
            conn.commit()

    def log(self, case_id: str, kind: str, detail: dict[str, Any] | None = None) -> None:
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO case_events (case_id, kind, detail, created_at)
                       VALUES (%s, %s, %s::jsonb, %s)""",
                    (case_id, kind, json.dumps(detail or {}, ensure_ascii=False), utc_now()),
                )
            conn.commit()

    def events(self, case_id: str, limit: int = 20) -> list[dict[str, Any]]:
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT kind, detail, created_at FROM case_events
                       WHERE case_id = %s ORDER BY event_id DESC LIMIT %s""",
                    (case_id, limit),
                )
                rows = cur.fetchall()
        return [{"kind": kind, "detail": detail, "at": at.isoformat()} for kind, detail, at in rows]

    def healthy(self) -> bool:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            return True
        except Exception:
            return False

    def backend(self) -> str:
        return "postgres"

    def probe(self) -> str | None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            return None
        except StoreError as exc:
            return scrub(str(exc))
        except Exception as exc:  # noqa: BLE001 - report, never raise, from a health check
            return scrub(f"{type(exc).__name__}: {exc}")


_STORE: Store | None = None


def open_store(url: str | None = None) -> Store:
    """Return the configured store, building it once per process."""
    global _STORE
    if url is None and _STORE is not None:
        return _STORE
    target = url or os.environ.get("DATABASE_URL") or os.environ.get("CLAUSE_DATABASE_URL")
    if target and target.startswith(("postgres://", "postgresql://")):
        store: Store = PostgresStore(target)
    else:
        store = SQLiteStore(target)
    if url is None:
        _STORE = store
    return store


def reset_store_cache() -> None:
    """Tests use this after changing the environment."""
    global _STORE
    _STORE = None
