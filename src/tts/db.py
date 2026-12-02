"""Supabase (Postgres) storage: raw JSON per entity, upserted by id."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"


class Database:
    def __init__(self, url: str):
        # prepare_threshold=None: Supabase 풀러(pgbouncer)와 호환되도록 prepared statement 비활성화
        self.conn = psycopg.connect(url, autocommit=True, prepare_threshold=None)

    def close(self) -> None:
        self.conn.close()

    def migrate(self) -> None:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            self.conn.execute(path.read_text())

    # ---- tokens ----------------------------------------------------------

    def load_tokens(self, app_key: str) -> dict | None:
        row = self.conn.execute("SELECT data FROM tiktok.auth_tokens WHERE app_key = %s", (app_key,)).fetchone()
        return row[0] if row else None

    def save_tokens(self, app_key: str, tokens: dict) -> None:
        self.conn.execute(
            """
            INSERT INTO tiktok.auth_tokens (app_key, data, updated_at) VALUES (%s, %s, now())
            ON CONFLICT (app_key) DO UPDATE SET data = excluded.data, updated_at = now()
            """,
            (app_key, Jsonb(tokens)),
        )

    # ---- sync cursor -----------------------------------------------------

    def get_cursor(self, shop_id: str, entity: str) -> datetime | None:
        row = self.conn.execute(
            "SELECT cursor_ts FROM tiktok.sync_state WHERE shop_id = %s AND entity = %s", (shop_id, entity)
        ).fetchone()
        return row[0] if row else None

    def set_cursor(self, shop_id: str, entity: str, cursor: datetime) -> None:
        self.conn.execute(
            """
            INSERT INTO tiktok.sync_state (shop_id, entity, cursor_ts, updated_at) VALUES (%s, %s, %s, now())
            ON CONFLICT (shop_id, entity) DO UPDATE SET cursor_ts = excluded.cursor_ts, updated_at = now()
            """,
            (shop_id, entity, cursor),
        )

    # ---- upsert ----------------------------------------------------------

    def upsert_raw(self, table: str, shop_id: str, records: list[dict]) -> int:
        if table not in {"orders_raw"}:
            raise ValueError(f"unknown table {table}")
        if not records:
            return 0
        rows = [
            (str(r["id"]), shop_id, _ts(r.get("create_time")), _ts(r.get("update_time")), Jsonb(r))
            for r in records
        ]
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.executemany(
                f"""
                INSERT INTO tiktok.{table} (id, shop_id, create_time, update_time, ingested_at, payload)
                VALUES (%s, %s, %s, %s, now(), %s)
                ON CONFLICT (id) DO UPDATE SET
                  shop_id = excluded.shop_id,
                  create_time = excluded.create_time,
                  update_time = excluded.update_time,
                  ingested_at = now(),
                  payload = excluded.payload
                WHERE tiktok.{table}.update_time IS NULL
                   OR excluded.update_time >= tiktok.{table}.update_time
                """,
                rows,
            )
        return len(rows)


def _ts(epoch: int | None) -> datetime | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
