"""Supabase (Postgres) storage: raw JSON per entity, upserted by id."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"

BASE_COLUMNS = ["id", "shop_id", "create_time", "update_time", "payload"]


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

    def upsert(self, table: str, rows: list[dict], only_if_newer: bool = True) -> int:
        """Upsert rows into tiktok.<table> by id.

        Each row needs the BASE_COLUMNS (payload as a dict); any extra keys are
        written to same-named columns. With only_if_newer, an existing row is
        kept when the incoming update_time is older (stale page / overlap).
        """
        if not rows:
            return 0
        cols = BASE_COLUMNS + sorted(k for k in rows[0] if k not in BASE_COLUMNS)
        tbl = sql.Identifier("tiktok", table)
        updates = [sql.SQL("{c} = excluded.{c}").format(c=sql.Identifier(c)) for c in cols if c != "id"]
        updates.append(sql.SQL("ingested_at = now()"))
        cond = sql.SQL("")
        if only_if_newer:
            cond = sql.SQL(" WHERE {t}.update_time IS NULL OR excluded.update_time >= {t}.update_time").format(t=tbl)
        query = sql.SQL(
            "INSERT INTO {t} ({cols}, ingested_at) VALUES ({vals}, now()) ON CONFLICT (id) DO UPDATE SET {upd}{cond}"
        ).format(
            t=tbl,
            cols=sql.SQL(", ").join(map(sql.Identifier, cols)),
            vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
            upd=sql.SQL(", ").join(updates),
            cond=cond,
        )
        values = [tuple(Jsonb(r[c]) if c == "payload" else r.get(c) for c in cols) for r in rows]
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.executemany(query, values)
        return len(rows)

    def upsert_raw(self, table: str, shop_id: str, records: list[dict]) -> int:
        """Records with id/create_time/update_time (unix seconds) at the top level."""
        return self.upsert(
            table,
            [
                {
                    "id": str(r["id"]),
                    "shop_id": shop_id,
                    "create_time": ts(r.get("create_time")),
                    "update_time": ts(r.get("update_time")),
                    "payload": r,
                }
                for r in records
            ],
        )

    # ---- finance helpers -------------------------------------------------

    def statements_missing_transactions(self, shop_id: str) -> list[str]:
        rows = self.conn.execute(
            """
            SELECT id FROM tiktok.finance_statements
            WHERE shop_id = %s AND txn_synced_at IS NULL ORDER BY create_time
            """,
            (shop_id,),
        ).fetchall()
        return [r[0] for r in rows]

    def mark_transactions_synced(self, statement_id: str) -> None:
        self.conn.execute("UPDATE tiktok.finance_statements SET txn_synced_at = now() WHERE id = %s", (statement_id,))


def ts(epoch: int | str | None) -> datetime | None:
    if epoch in (None, "", 0):
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
