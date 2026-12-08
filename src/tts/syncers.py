"""Per-entity incremental syncs: TikTok Shop -> Cloudflare D1.

Every syncer takes (ctx) and is safe to re-run: rows are upserted by id and
each syncer re-reads a small overlap window before its saved cursor.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable
from zoneinfo import ZoneInfo

from .client import TikTokShopClient
from .config import Config
from .db import Database, ts

log = logging.getLogger(__name__)

SHOP_TZ = ZoneInfo("Europe/London")  # analytics dates are in the shop's registered timezone
BATCH = 500


@dataclass
class Ctx:
    cfg: Config
    db: Database
    client: TikTokShopClient
    shop_id: str
    now: datetime

    def initial_start(self) -> datetime:
        return datetime.combine(self.cfg.start_date, datetime.min.time(), tzinfo=timezone.utc)


def _batched_upsert(db: Database, table: str, rows: Iterable[dict], only_if_newer: bool = True) -> int:
    total, buf = 0, []
    for row in rows:
        buf.append(row)
        if len(buf) >= BATCH:
            total += db.upsert(table, buf, only_if_newer)
            buf = []
    return total + db.upsert(table, buf, only_if_newer)


def _windowed(
    ctx: Ctx,
    entity: str,
    start: datetime,
    window: timedelta,
    fetch: Callable[[int, int], Iterable[dict]],
    table: str,
    to_row: Callable[[dict], dict],
    only_if_newer: bool = True,
) -> None:
    """Walk [start, now) in windows, upsert each, and advance the cursor per window."""
    while start < ctx.now:
        end = min(start + window, ctx.now)
        n = _batched_upsert(
            ctx.db, table, (to_row(r) for r in fetch(int(start.timestamp()), int(end.timestamp()))), only_if_newer
        )
        ctx.db.set_cursor(ctx.shop_id, entity, end)
        log.info("  [%s] %s ~ %s: %d건", entity, start, end, n)
        start = end


def _raw_row(ctx: Ctx, r: dict, id_key: str = "id") -> dict:
    return {
        "id": str(r[id_key]),
        "shop_id": ctx.shop_id,
        "create_time": ts(r.get("create_time")),
        "update_time": ts(r.get("update_time")),
        "payload": r,
    }


# ---- orders ----------------------------------------------------------------


def sync_orders(ctx: Ctx) -> None:
    cursor = ctx.db.get_cursor(ctx.shop_id, "orders")
    start = (cursor - timedelta(hours=1)) if cursor else ctx.now - timedelta(days=ctx.cfg.backfill_days)
    _windowed(
        ctx, "orders", start, timedelta(days=3),
        lambda ge, lt: ctx.client.search_orders(ge, lt),
        "orders_raw", lambda r: _raw_row(ctx, r),
    )


# ---- returns / refunds -----------------------------------------------------


def sync_returns(ctx: Ctx) -> None:
    cursor = ctx.db.get_cursor(ctx.shop_id, "returns")
    start = (cursor - timedelta(hours=1)) if cursor else ctx.initial_start()
    _windowed(
        ctx, "returns", start, timedelta(days=7),
        lambda ge, lt: ctx.client.paginate(
            "POST", "/return_refund/202309/returns/search", "return_orders",
            params={"page_size": 50},
            body={"update_time_ge": ge, "update_time_lt": lt},
        ),
        "returns_raw", lambda r: _raw_row(ctx, r, "return_id"),
    )


# ---- finance ---------------------------------------------------------------


def sync_finance(ctx: Ctx) -> None:
    # 1) statements: re-read the last 14 days so payment_status (PROCESSING -> PAID) gets updated
    cursor = ctx.db.get_cursor(ctx.shop_id, "finance_statements")
    start = (cursor - timedelta(days=14)) if cursor else ctx.initial_start()
    statements = ctx.client.paginate(
        "GET", "/finance/202309/statements", "statements",
        params={
            "statement_time_ge": int(start.timestamp()),
            "statement_time_lt": int(ctx.now.timestamp()),
            "sort_field": "statement_time",
            "page_size": 100,
        },
    )
    n = _batched_upsert(
        ctx.db, "finance_statements",
        (
            {
                "id": str(s["id"]),
                "shop_id": ctx.shop_id,
                "create_time": ts(s.get("statement_time")),
                "update_time": ts(s.get("payment_time")) or ts(s.get("statement_time")),
                "payload": s,
            }
            for s in statements
        ),
        only_if_newer=False,
    )
    ctx.db.set_cursor(ctx.shop_id, "finance_statements", ctx.now)
    log.info("  [finance_statements] %s 이후: %d건", start, n)

    # 2) transactions: once per statement (a settled statement's transactions don't change)
    pending = ctx.db.statements_missing_transactions(ctx.shop_id)
    for i, statement_id in enumerate(pending, 1):
        header: dict = {}
        txns = ctx.client.paginate(
            "GET", f"/finance/202501/statements/{statement_id}/statement_transactions", "transactions",
            params={"sort_field": "order_create_time", "page_size": 100},
            on_page=lambda d: header.setdefault("create_time", d.get("create_time")),
        )

        def to_row(t: dict) -> dict:
            tid = t.get("id") or t.get("adjustment_id") or t.get("reserve_id")
            return {
                "id": str(tid),
                "shop_id": ctx.shop_id,
                "create_time": ts(t.get("order_create_time")),
                "update_time": ts(header.get("create_time")),
                "payload": t,
                "statement_id": statement_id,
            }

        n = _batched_upsert(ctx.db, "finance_transactions", (to_row(t) for t in txns), only_if_newer=False)
        ctx.db.mark_transactions_synced(statement_id)
        log.info("  [finance_transactions] 정산서 %s (%d/%d): %d건", statement_id, i, len(pending), n)


# ---- affiliate (creator) orders -------------------------------------------

AFFILIATE_REFRESH_DAYS = 30  # commission/status keeps changing until settlement


def sync_affiliate_orders(ctx: Ctx) -> None:
    # The API only filters by create_time, so: new orders every run, plus a
    # once-a-day re-read of the last 30 days to pick up status/commission changes.
    last_refresh = ctx.db.get_cursor(ctx.shop_id, "affiliate_orders_refresh")
    cursor = ctx.db.get_cursor(ctx.shop_id, "affiliate_orders")
    if cursor is None:
        start = ctx.initial_start()
    elif last_refresh is None or ctx.now - last_refresh > timedelta(hours=20):
        start = max(ctx.now - timedelta(days=AFFILIATE_REFRESH_DAYS), ctx.initial_start())
        log.info("  [affiliate_orders] 최근 %d일 재수집", AFFILIATE_REFRESH_DAYS)
    else:
        start = cursor - timedelta(hours=1)

    def to_row(o: dict) -> dict:
        return {
            "id": str(o["id"]),
            "shop_id": ctx.shop_id,
            "create_time": ts(o.get("create_time")),
            "update_time": ctx.now,
            "payload": o,
        }

    _windowed(
        ctx, "affiliate_orders", start, timedelta(days=3),
        lambda ge, lt: ctx.client.paginate(
            "POST", "/affiliate_seller/202410/orders/search", "orders",
            params={"page_size": 100},
            body={"create_time_ge": ge, "create_time_lt": lt},
        ),
        "affiliate_orders_raw", to_row, only_if_newer=False,
    )
    if cursor is None or start < cursor - timedelta(hours=1):
        ctx.db.set_cursor(ctx.shop_id, "affiliate_orders_refresh", ctx.now)


# ---- analytics -------------------------------------------------------------

ANALYTICS_RECHECK_DAYS = 3  # recent days can still be revised


def _dates(start: date, end_exclusive: date) -> Iterable[date]:
    d = start
    while d < end_exclusive:
        yield d
        d += timedelta(days=1)


def sync_analytics(ctx: Ctx) -> None:
    today = ctx.now.astimezone(SHOP_TZ).date()
    cursor = ctx.db.get_cursor(ctx.shop_id, "analytics")
    start = (cursor.date() - timedelta(days=ANALYTICS_RECHECK_DAYS)) if cursor else ctx.cfg.start_date

    # 1) shop daily, in 30-day chunks
    latest: date | None = None
    chunk_start = start
    while chunk_start < today:
        chunk_end = min(chunk_start + timedelta(days=30), today)
        data = ctx.client.request(
            "GET", "/analytics/202509/shop/performance",
            params={
                "start_date_ge": chunk_start.isoformat(),
                "end_date_lt": chunk_end.isoformat(),
                "granularity": "1D",
                "currency": "LOCAL",
            },
        )
        if data.get("latest_available_date"):
            latest = date.fromisoformat(data["latest_available_date"])
        rows = [
            {
                "id": iv["start_date"],
                "shop_id": ctx.shop_id,
                "create_time": None,
                "update_time": ctx.now,
                "payload": iv,
                "date": date.fromisoformat(iv["start_date"]),
            }
            for iv in (data.get("performance") or {}).get("intervals") or []
        ]
        log.info("  [analytics_shop_daily] %s ~ %s: %d일", chunk_start, chunk_end, ctx.db.upsert("analytics_shop_daily", rows, False))
        chunk_start = chunk_end

    # 2) product & SKU per day, up to the latest date TikTok says is ready
    last_ready = latest or (today - timedelta(days=1))
    for d in _dates(start, last_ready + timedelta(days=1)):
        day = {"start_date_ge": d.isoformat(), "end_date_lt": (d + timedelta(days=1)).isoformat(), "currency": "LOCAL"}
        products = ctx.client.paginate(
            "GET", "/analytics/202509/shop_products/performance", "products", params={**day, "page_size": 100}
        )
        np_ = _batched_upsert(
            ctx.db, "analytics_product_daily",
            (
                {
                    "id": f"{d}:{p['id']}", "shop_id": ctx.shop_id, "create_time": None, "update_time": ctx.now,
                    "payload": p, "date": d, "product_id": str(p["id"]),
                }
                for p in products
            ),
            only_if_newer=False,
        )
        skus = ctx.client.paginate(
            "GET", "/analytics/202509/shop_skus/performance", "skus", params={**day, "page_size": 100}
        )
        ns = _batched_upsert(
            ctx.db, "analytics_sku_daily",
            (
                {
                    "id": f"{d}:{s['id']}", "shop_id": ctx.shop_id, "create_time": None, "update_time": ctx.now,
                    "payload": s, "date": d, "product_id": str(s.get("product_id")), "sku_id": str(s["id"]),
                }
                for s in skus
            ),
            only_if_newer=False,
        )
        ctx.db.set_cursor(ctx.shop_id, "analytics", datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc))
        log.info("  [analytics] %s: 상품 %d, SKU %d", d, np_, ns)


VIDEO_RECHECK_DAYS = 7
VIDEO_ACCOUNT_TYPES = ["AFFILIATE_ACCOUNTS", "OFFICIAL_ACCOUNTS", "MARKETING_ACCOUNTS"]


def sync_analytics_content(ctx: Ctx) -> None:
    """Per day: videos by account type (incl. creator/affiliate videos) and, for every
    product that appears in analytics_product_daily, its top creators & top contents.

    Runs after `analytics`, and only up to the last day `analytics` has covered.
    """
    analytics_cursor = ctx.db.get_cursor(ctx.shop_id, "analytics")
    if analytics_cursor is None:
        log.info("  [analytics_content] analytics 가 아직 수집되지 않아 건너뜀")
        return
    last_day = analytics_cursor.date()
    cursor = ctx.db.get_cursor(ctx.shop_id, "analytics_content")
    # Video metrics keep being revised for about a week, so videos re-read 7 days;
    # product detail (59 calls/day) only re-reads the usual 3 days.
    start = (cursor.date() - timedelta(days=VIDEO_RECHECK_DAYS)) if cursor else ctx.cfg.start_date
    detail_from = (cursor.date() - timedelta(days=ANALYTICS_RECHECK_DAYS)) if cursor else ctx.cfg.start_date

    # Days already collected but not yet in the dashboard tables: publish them first,
    # so the site has data before the (slow) API loop below finishes.
    for day in ctx.db.unpublished_video_days(ctx.shop_id):
        log.info("  [analytics_content] %s: 대시보드 테이블 반영 (영상 %d)", day, ctx.db.publish_videos(ctx.shop_id, day))

    for d in _dates(start, last_day + timedelta(days=1)):
        day = {"start_date_ge": d.isoformat(), "end_date_lt": (d + timedelta(days=1)).isoformat(), "currency": "LOCAL"}

        n_videos = 0
        for account_type in VIDEO_ACCOUNT_TYPES:
            videos = ctx.client.paginate(
                "GET", "/analytics/202509/shop_videos/performance", "videos",
                params={**day, "page_size": 100, "account_type": account_type},
            )
            n_videos += _batched_upsert(
                ctx.db, "analytics_video_daily",
                (
                    {
                        "id": f"{d}:{v['id']}", "shop_id": ctx.shop_id, "create_time": None, "update_time": ctx.now,
                        "payload": v, "date": d, "video_id": str(v["id"]),
                        "account_type": account_type, "username": v.get("username"),
                    }
                    for v in videos
                ),
                only_if_newer=False,
            )

        rows = []
        for pid in (ctx.db.product_ids_for_date(ctx.shop_id, d) if d >= detail_from else []):
            data = ctx.client.request(
                "GET", f"/analytics/202509/shop_products/{pid}/performance",
                params={**day, "granularity": "ALL"},
            )
            rows.append(
                {
                    "id": f"{d}:{pid}", "shop_id": ctx.shop_id, "create_time": None, "update_time": ctx.now,
                    "payload": data.get("performance") or {}, "date": d, "product_id": pid,
                }
            )
        n_products = ctx.db.upsert("analytics_product_detail_daily", rows, only_if_newer=False)

        if cursor is None or d > cursor.date():
            ctx.db.set_cursor(
                ctx.shop_id, "analytics_content", datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc)
            )
        ctx.db.publish_videos(ctx.shop_id, d)
        log.info("  [analytics_content] %s: 영상 %d, 상품 상세 %d", d, n_videos, n_products)


SYNCERS: dict[str, Callable[[Ctx], None]] = {
    "orders": sync_orders,
    "returns": sync_returns,
    "finance": sync_finance,
    "affiliate_orders": sync_affiliate_orders,
    "analytics": sync_analytics,
    "analytics_content": sync_analytics_content,
}

# 기본 수집 대상. affiliate_orders 는 앱에 제휴(Affiliate) 권한이 생기면 추가.
DEFAULT_ENTITIES = ["orders", "returns", "finance", "analytics", "analytics_content"]
