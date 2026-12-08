"""Storage on Cloudflare D1 (SQLite): raw JSON per entity, upserted by id.

The SQL runs through an *executor*:
- D1Executor   -> Cloudflare D1 HTTP API (production)
- SqliteExecutor -> local sqlite3 (tests; D1 is SQLite, so the SQL is identical)
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import requests

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
BASE_COLUMNS = ["id", "shop_id", "create_time", "update_time", "payload"]
TS_FORMAT = "%Y-%m-%d %H:%M:%S"
# One upsert request carries rows as a single JSON parameter; keep it well under D1's 2MB value limit.
MAX_BATCH_BYTES = 900_000
IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


class Executor(Protocol):
    def execute(self, sql: str, params: list[Any] | None = None) -> list[dict]: ...


# ---- executors -----------------------------------------------------------


class D1Executor:
    API = "https://api.cloudflare.com/client/v4"

    def __init__(self, account_id: str, api_token: str, database_name: str, location_hint: str = "weur"):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {api_token.strip()}"
        self.account_url = f"{self.API}/accounts/{account_id.strip()}/d1/database"
        try:
            self.database_id = self._ensure_database(database_name, location_hint)
        except RuntimeError as e:
            if " 401" in str(e) or " 403" in str(e):
                raise RuntimeError(f"{e}\nCloudflare 인증 진단:\n{self.diagnose()}") from e
            if " 404" not in str(e):
                raise
            # CF_ACCOUNT_ID is wrong: use the account this token can see, if there is exactly one.
            accounts = self._call("GET", f"{self.API}/accounts") or []
            listing = ", ".join(f"{a.get('name')} ({a.get('id')})" for a in accounts) or "없음"
            if len(accounts) != 1:
                raise RuntimeError(
                    f"{e}\nCF_ACCOUNT_ID 값이 올바르지 않습니다. 이 토큰으로 접근 가능한 계정: {listing}"
                ) from e
            log.warning(
                "CF_ACCOUNT_ID 값이 올바르지 않아 토큰의 계정 %s 를 사용합니다. GitHub Secret CF_ACCOUNT_ID 를 이 값으로 고쳐 주세요.",
                listing,
            )
            self.account_url = f"{self.API}/accounts/{accounts[0]['id']}/d1/database"
            self.database_id = self._ensure_database(database_name, location_hint)
        self.query_url = f"{self.account_url}/{self.database_id}/query"

    def _call(self, method: str, url: str, **kw) -> Any:
        for attempt in range(5):
            resp = self.session.request(method, url, timeout=120, **kw)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(2**attempt)
                continue
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if not resp.ok or not body.get("success", False):
                raise RuntimeError(f"D1 API 오류 {resp.status_code}: {body.get('errors') or resp.text[:500]}")
            return body["result"]
        raise RuntimeError("unreachable")

    def diagnose(self) -> str:
        """Explain a credential problem without printing the token."""
        lines = []
        for label, url in [
            ("계정 토큰(Account API token)", f"{self.account_url.rsplit('/d1/', 1)[0]}/tokens/verify"),
            ("사용자 토큰(User API token)", f"{self.API}/user/tokens/verify"),
        ]:
            try:
                r = self.session.get(url, timeout=30)
                b = r.json()
                status = (b.get("result") or {}).get("status")
                lines.append(f"- {label} 확인: HTTP {r.status_code}, status={status}, errors={b.get('errors')}")
            except Exception as e:  # noqa: BLE001
                lines.append(f"- {label} 확인 실패: {e}")
        token = self.session.headers["Authorization"][7:]
        lines.append(f"- 토큰 길이 {len(token)}자, 앞뒤 공백 {'있음' if token != token.strip() else '없음'}")
        return "\n".join(lines)

    def _ensure_database(self, name: str, location_hint: str) -> str:
        for db in self._call("GET", self.account_url, params={"name": name}) or []:
            if db.get("name") == name:
                return db["uuid"]
        created = self._call("POST", self.account_url, json={"name": name, "primary_location_hint": location_hint})
        return created["uuid"]

    def execute(self, sql: str, params: list[Any] | None = None) -> list[dict]:
        result = self._call("POST", self.query_url, json={"sql": sql, "params": params or []})
        return result[0].get("results") or [] if result else []


class SqliteExecutor:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row

    def execute(self, sql: str, params: list[Any] | None = None) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, params or [])]


# ---- database ------------------------------------------------------------


def fmt(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).strftime(TS_FORMAT)
    if isinstance(v, date):
        return v.isoformat()
    return v


def parse_ts(s: str | None) -> datetime | None:
    return datetime.strptime(s, TS_FORMAT).replace(tzinfo=timezone.utc) if s else None


def _now() -> str:
    return datetime.now(timezone.utc).strftime(TS_FORMAT)


class Database:
    def __init__(self, executor: Executor):
        self.x = executor

    def close(self) -> None:
        pass

    def migrate(self) -> None:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            text = re.sub(r"--[^\n]*", "", path.read_text())
            for stmt in (s.strip() for s in text.split(";")):
                if stmt:
                    self.x.execute(stmt)

    # ---- tokens ----------------------------------------------------------

    def load_tokens(self, app_key: str) -> dict | None:
        rows = self.x.execute("SELECT data FROM auth_tokens WHERE app_key = ?", [app_key])
        return json.loads(rows[0]["data"]) if rows else None

    def save_tokens(self, app_key: str, tokens: dict) -> None:
        self.x.execute(
            """
            INSERT INTO auth_tokens (app_key, data, updated_at) VALUES (?, ?, ?)
            ON CONFLICT (app_key) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at
            """,
            [app_key, json.dumps(tokens), _now()],
        )

    # ---- sync cursor -----------------------------------------------------

    def get_cursor(self, shop_id: str, entity: str) -> datetime | None:
        rows = self.x.execute(
            "SELECT cursor_ts FROM sync_state WHERE shop_id = ? AND entity = ?", [shop_id, entity]
        )
        return parse_ts(rows[0]["cursor_ts"]) if rows else None

    def set_cursor(self, shop_id: str, entity: str, cursor: datetime) -> None:
        self.x.execute(
            """
            INSERT INTO sync_state (shop_id, entity, cursor_ts, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT (shop_id, entity) DO UPDATE SET cursor_ts = excluded.cursor_ts, updated_at = excluded.updated_at
            """,
            [shop_id, entity, fmt(cursor), _now()],
        )

    # ---- upsert ----------------------------------------------------------

    def upsert(self, table: str, rows: list[dict], only_if_newer: bool = True) -> int:
        """Upsert rows into <table> by id.

        Each row needs the BASE_COLUMNS (payload as a dict); extra keys go to
        same-named columns. With only_if_newer, an existing row is kept when the
        incoming update_time is older. Rows are sent as one JSON parameter per
        request (json_each), so a whole batch is a single D1 call.
        """
        if not rows:
            return 0
        cols = BASE_COLUMNS + sorted(k for k in rows[0] if k not in BASE_COLUMNS)
        for name in [table, *cols]:
            if not IDENT.match(name):
                raise ValueError(f"invalid identifier {name!r}")
        select = ", ".join(f"json_extract(value, '$.{c}')" for c in cols)
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        cond = f" WHERE {table}.update_time IS NULL OR excluded.update_time >= {table}.update_time" if only_if_newer else ""
        sql = (
            f"INSERT INTO {table} ({', '.join(cols)}, ingested_at) "
            f"SELECT {select}, ? FROM json_each(?) WHERE true "
            f"ON CONFLICT (id) DO UPDATE SET {updates}, ingested_at = excluded.ingested_at{cond}"
        )
        now = _now()
        batch: list[str] = []
        size = 0
        for r in rows:
            item = json.dumps(
                {c: (json.dumps(r[c], ensure_ascii=False) if c == "payload" else fmt(r.get(c))) for c in cols},
                ensure_ascii=False,
            )
            if batch and size + len(item) > MAX_BATCH_BYTES:
                self.x.execute(sql, [now, "[" + ",".join(batch) + "]"])
                batch, size = [], 0
            batch.append(item)
            size += len(item) + 1
        self.x.execute(sql, [now, "[" + ",".join(batch) + "]"])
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
        rows = self.x.execute(
            "SELECT id FROM finance_statements WHERE shop_id = ? AND txn_synced_at IS NULL ORDER BY create_time",
            [shop_id],
        )
        return [r["id"] for r in rows]

    def product_ids_for_date(self, shop_id: str, day: date) -> list[str]:
        rows = self.x.execute(
            "SELECT DISTINCT product_id FROM analytics_product_daily WHERE shop_id = ? AND date = ? ORDER BY product_id",
            [shop_id, day.isoformat()],
        )
        return [r["product_id"] for r in rows]

    def unpublished_video_days(self, shop_id: str) -> list[str]:
        """Days that have raw video rows but were never published to the dashboard tables."""
        rows = self.x.execute(
            "SELECT DISTINCT date FROM analytics_video_daily "
            "WHERE shop_id = ? AND date NOT IN (SELECT date FROM sync_log) ORDER BY date",
            [shop_id],
        )
        return [r["date"] for r in rows]

    def publish_videos(self, shop_id: str, day: date | str) -> int:
        """Copy one day of analytics_video_daily into the dashboard tables
        (videos, video_daily, products, video_products, sync_log).

        Only rows whose values changed are written, so re-publishing a day is cheap.
        """
        d = fmt(day)
        src = "FROM analytics_video_daily a WHERE a.shop_id = ?1 AND a.date = ?2"
        now = int(datetime.now(timezone.utc).timestamp())
        self.x.execute(
            f"""INSERT INTO video_daily (date, video_id, gmv, views, sku_orders, units_sold, ctr)
            SELECT a.date, a.video_id,
                   ROUND(COALESCE(CAST(json_extract(a.payload, '$.gmv.amount') AS REAL), 0), 2),
                   CAST(COALESCE(json_extract(a.payload, '$.views'), 0) AS INTEGER),
                   CAST(COALESCE(json_extract(a.payload, '$.sku_orders'), 0) AS INTEGER),
                   CAST(COALESCE(json_extract(a.payload, '$.units_sold'), json_extract(a.payload, '$.items_sold'), 0) AS INTEGER),
                   COALESCE(CAST(json_extract(a.payload, '$.click_through_rate') AS REAL), 0)
            {src}
            ON CONFLICT(date, video_id) DO UPDATE SET gmv = excluded.gmv, views = excluded.views,
              sku_orders = excluded.sku_orders, units_sold = excluded.units_sold, ctr = excluded.ctr
            WHERE video_daily.gmv IS NOT excluded.gmv OR video_daily.views IS NOT excluded.views
              OR video_daily.sku_orders IS NOT excluded.sku_orders
              OR video_daily.units_sold IS NOT excluded.units_sold OR video_daily.ctr IS NOT excluded.ctr""",
            [shop_id, d],
        )
        self.x.execute(
            f"""INSERT INTO videos (video_id, title, username, post_time, updated_at)
            SELECT a.video_id, COALESCE(json_extract(a.payload, '$.title'), ''), COALESCE(a.username, ''),
                   COALESCE(json_extract(a.payload, '$.video_post_time'), ''), ?3
            {src}
            ON CONFLICT(video_id) DO UPDATE SET
              title = COALESCE(NULLIF(excluded.title, ''), videos.title),
              username = COALESCE(NULLIF(excluded.username, ''), videos.username),
              post_time = COALESCE(NULLIF(excluded.post_time, ''), videos.post_time),
              updated_at = excluded.updated_at
            WHERE (excluded.title <> '' AND excluded.title IS NOT videos.title)
              OR (excluded.username <> '' AND excluded.username IS NOT videos.username)
              OR (excluded.post_time <> '' AND excluded.post_time IS NOT videos.post_time)""",
            [shop_id, d, now],
        )
        self.x.execute(
            """INSERT OR IGNORE INTO video_products (video_id, product_id)
            SELECT a.video_id, CAST(json_extract(p.value, '$.id') AS TEXT)
            FROM analytics_video_daily a, json_each(a.payload, '$.products') p
            WHERE a.shop_id = ?1 AND a.date = ?2 AND json_extract(p.value, '$.id') IS NOT NULL""",
            [shop_id, d],
        )
        self.x.execute(
            """INSERT INTO products (product_id, name)
            SELECT CAST(json_extract(p.value, '$.id') AS TEXT), MAX(json_extract(p.value, '$.name'))
            FROM analytics_video_daily a, json_each(a.payload, '$.products') p
            WHERE a.shop_id = ?1 AND a.date = ?2 AND json_extract(p.value, '$.id') IS NOT NULL
              AND COALESCE(json_extract(p.value, '$.name'), '') <> ''
            GROUP BY 1
            ON CONFLICT(product_id) DO UPDATE SET name = excluded.name WHERE products.name IS NOT excluded.name""",
            [shop_id, d],
        )
        n = self.x.execute(f"SELECT COUNT(*) AS n {src}", [shop_id, d])[0]["n"]
        self.x.execute("INSERT OR REPLACE INTO sync_log (date, videos, synced_at) VALUES (?, ?, ?)", [d, n, now])
        return n

    def mark_transactions_synced(self, statement_id: str) -> None:
        self.x.execute("UPDATE finance_statements SET txn_synced_at = ? WHERE id = ?", [_now(), statement_id])


def ts(epoch: int | str | None) -> datetime | None:
    if epoch in (None, "", 0):
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
