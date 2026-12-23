"""Local storage: data folder, SQLite database and the operating system's secret store.

Nothing here lives inside the source folder, so a Git checkout never contains personal data.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brands (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, tagline TEXT NOT NULL DEFAULT '', website TEXT NOT NULL DEFAULT '',
  primary_color TEXT NOT NULL, accent_color TEXT NOT NULL, hashtags TEXT NOT NULL DEFAULT '',
  post_time TEXT NOT NULL DEFAULT '18:00', logo TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channels (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('facebook','instagram')), ext_id TEXT NOT NULL,
  name TEXT NOT NULL, page_id TEXT NOT NULL, brand_id INTEGER REFERENCES brands(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'connected', error TEXT, demo INTEGER NOT NULL DEFAULT 0, UNIQUE (kind, ext_id));
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL REFERENCES brands(id), title TEXT NOT NULL DEFAULT '',
  caption TEXT NOT NULL DEFAULT '', hashtags TEXT NOT NULL DEFAULT '', channel_ids TEXT NOT NULL DEFAULT '[]',
  scheduled_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS media (
  id INTEGER PRIMARY KEY, post_id INTEGER REFERENCES posts(id) ON DELETE CASCADE, position INTEGER NOT NULL DEFAULT 0,
  file TEXT NOT NULL, kind TEXT NOT NULL, width INTEGER, height INTEGER, bytes INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries (
  id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  channel_id INTEGER NOT NULL REFERENCES channels(id), status TEXT NOT NULL DEFAULT 'queued', due_at TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, started_at TEXT, done_at TEXT, ext_id TEXT, url TEXT, error TEXT,
  UNIQUE (post_id, channel_id));
CREATE INDEX IF NOT EXISTS ix_due ON deliveries(status, due_at);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL, post_id INTEGER);
"""

DEFAULTS = {"practice": True, "paused": False, "late_minutes": 120, "meta_app_id": "", "meta_config_id": "", "ai_model": ""}


def data_dir() -> Path:
    if os.environ.get("JDTRIX_HOME"):
        return Path(os.environ["JDTRIX_HOME"]).expanduser().resolve()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Jdtrix"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Jdtrix"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "jdtrix"


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(text: str) -> datetime:
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("a time needs a time zone")
    return dt.astimezone(timezone.utc)


class Store:
    def __init__(self, home: Path):
        self.home, self.media = home, home / "media"
        self.media.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(home / "jdtrix.db", isolation_level=None, check_same_thread=False, timeout=20)
        self.conn.row_factory = sqlite3.Row
        self.lock, self._depth = threading.RLock(), 0
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        """All-or-nothing change; nested blocks join the outer one."""
        with self.lock:
            if self._depth == 0:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
                if self._depth == 1:
                    self.conn.execute("COMMIT")
            except BaseException:
                if self._depth == 1 and self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise
            finally:
                self._depth -= 1

    def run(self, sql: str, *args) -> int:
        """Execute; returns the new row id for INSERT, otherwise the number of changed rows."""
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid if sql.lstrip()[:6].upper() == "INSERT" else cur.rowcount

    def all(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def get(self, key: str):
        row = self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(row["value"]) if row else DEFAULTS.get(key)

    def set(self, key: str, value) -> None:
        self.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value))

    def event(self, level: str, message: str, post_id: int | None = None) -> None:
        self.run("INSERT INTO events(at,level,message,post_id) VALUES(?,?,?,?)", iso(now()), level, message[:500], post_id)

    def snapshot(self, dest: Path) -> None:
        copy = sqlite3.connect(dest)
        with self.lock:
            self.conn.backup(copy)
        copy.close()


class VaultError(RuntimeError):
    pass


class Vault:
    """Windows Credential Manager, macOS Keychain or Linux Secret Service, through `keyring`."""
    service = "Jdtrix"

    def _call(self, name: str, *args):
        import keyring
        from keyring.errors import KeyringError, PasswordDeleteError
        try:
            return getattr(keyring, name)(self.service, *args)
        except PasswordDeleteError:
            return None
        except KeyringError as exc:
            raise VaultError("This computer has no usable password store. On Linux install and unlock GNOME Keyring "
                             "or KWallet, then try again.") from exc

    def get(self, key: str) -> str | None:
        return self._call("get_password", key)

    def put(self, key: str, value: str) -> None:
        self._call("set_password", key, value)

    def delete(self, key: str) -> None:
        self._call("delete_password", key)


class MemoryVault(Vault):
    """Tests only."""

    def __init__(self):
        self.d: dict[str, str] = {}

    def get(self, key):
        return self.d.get(key)

    def put(self, key, value):
        self.d[key] = value

    def delete(self, key):
        self.d.pop(key, None)
