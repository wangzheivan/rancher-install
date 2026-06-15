from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, DB_PATH


class Storage:
    def __init__(self, path: Path = DB_PATH) -> None:
        self.path = path
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.init()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def init(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                create table if not exists cache (
                    key text primary key,
                    value text not null,
                    updated_at integer not null
                );
                create table if not exists uploads (
                    id text primary key,
                    filename text not null,
                    kind text not null,
                    path text not null,
                    created_at integer not null
                );
                create table if not exists installations (
                    id integer primary key autoincrement,
                    status text not null,
                    plan text not null,
                    created_at integer not null,
                    updated_at integer not null
                );
                create table if not exists logs (
                    id integer primary key autoincrement,
                    installation_id integer not null,
                    level text not null,
                    message text not null,
                    created_at integer not null
                );
                """
            )

    def get_cache(self, key: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("select value from cache where key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    def set_cache(self, key: str, value: dict[str, Any]) -> None:
        with self.connect() as db:
            db.execute(
                "insert into cache(key, value, updated_at) values(?, ?, ?) "
                "on conflict(key) do update set value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), int(time.time())),
            )

    def add_upload(self, upload_id: str, filename: str, kind: str, path: str) -> None:
        with self.connect() as db:
            db.execute(
                "insert into uploads(id, filename, kind, path, created_at) values(?, ?, ?, ?, ?)",
                (upload_id, filename, kind, path, int(time.time())),
            )

    def get_upload(self, upload_id: str) -> sqlite3.Row | None:
        with self.connect() as db:
            return db.execute("select * from uploads where id = ?", (upload_id,)).fetchone()

    def create_installation(self, plan: dict[str, Any]) -> int:
        now = int(time.time())
        with self.connect() as db:
            cursor = db.execute(
                "insert into installations(status, plan, created_at, updated_at) values(?, ?, ?, ?)",
                ("queued", json.dumps(plan, ensure_ascii=False), now, now),
            )
            return int(cursor.lastrowid)

    def update_installation_status(self, installation_id: int, status: str) -> None:
        with self.connect() as db:
            db.execute(
                "update installations set status = ?, updated_at = ? where id = ?",
                (status, int(time.time()), installation_id),
            )

    def get_installation(self, installation_id: int) -> sqlite3.Row | None:
        with self.connect() as db:
            return db.execute("select * from installations where id = ?", (installation_id,)).fetchone()

    def add_log(self, installation_id: int, level: str, message: str) -> None:
        with self.connect() as db:
            db.execute(
                "insert into logs(installation_id, level, message, created_at) values(?, ?, ?, ?)",
                (installation_id, level, message, int(time.time())),
            )

    def list_logs(self, installation_id: int, after_id: int = 0) -> list[sqlite3.Row]:
        with self.connect() as db:
            return list(
                db.execute(
                    "select * from logs where installation_id = ? and id > ? order by id asc",
                    (installation_id, after_id),
                )
            )


storage = Storage()

