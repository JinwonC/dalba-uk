"""End-to-end syncer tests with a fake TikTok client against SQLite (same dialect as D1)."""

from datetime import date, datetime, timezone

import pytest

from tts.config import Config
from tts.db import Database, SqliteExecutor
from tts.syncers import (
    Ctx,
    sync_affiliate_orders,
    sync_analytics,
    sync_analytics_content,
    sync_finance,
    sync_returns,
)

NOW = datetime(2026, 11, 5, 12, tzinfo=timezone.utc)
CFG = Config("k", "s", "acct", "tok", "db", 90, date(2026, 11, 1))
T = int(datetime(2026, 11, 2, 9, tzinfo=timezone.utc).timestamp())


class FakeClient:
    def __init__(self):
        self.calls = []

    def paginate(self, method, path, list_key, params=None, body=None, on_page=None):
        self.calls.append((path, params, body))
        pages = self._pages(path, params or {}, body or {})
        for i, items in enumerate(pages):
            data = {list_key: items, "next_page_token": "t" if i < len(pages) - 1 else ""}
            if "statement_transactions" in path:
                data["create_time"] = T + 86400
            if on_page:
                on_page(data)
            yield from items

    def request(self, method, path, params=None, body=None):
        self.calls.append((path, params, body))
        if path.startswith("/analytics/202509/shop_products/") and path.endswith("/performance"):
            pid = path.split("/")[4]
            return {"performance": {
                "top_creators": [{"creator_name": f"creator_{pid}", "creator_open_id": "oc1", "gmv": {"amount": "9.5"}, "items_sold": 2}],
                "top_contents": [{"type": "VIDEO", "contents": [{"content_id": "V1", "gmv": {"amount": "9.5"}, "items_sold": 2}]}],
            }}
        assert path == "/analytics/202509/shop/performance"
        start = date.fromisoformat(params["start_date_ge"])
        end = date.fromisoformat(params["end_date_lt"])
        ivs = []
        d = start
        while d < end:
            ivs.append({"start_date": d.isoformat(), "end_date": d.isoformat(), "sales": {"orders_count": 1}})
            d = date.fromordinal(d.toordinal() + 1)
        return {"latest_available_date": "2026-11-03", "performance": {"intervals": ivs}}

    def _pages(self, path, params, body):
        if path.startswith("/return_refund"):
            if body["update_time_ge"] <= T < body["update_time_lt"]:
                return [[{"return_id": "R1", "order_id": "O1", "create_time": T, "update_time": T}]]
            return [[]]
        if path == "/finance/202309/statements":
            return [[{"id": "S1", "statement_time": T, "payment_status": "PROCESSING"}],
                    [{"id": "S2", "statement_time": T + 86400, "payment_status": "PAID", "payment_time": T + 2 * 86400}]]
        if "statement_transactions" in path:
            sid = path.split("/")[4]
            return [[{"id": f"{sid}-T1", "order_id": "O1", "order_create_time": T - 3600, "type": "ORDER"}],
                    [{"adjustment_id": f"{sid}-A1", "type": "LOGISTICS_REIMBURSEMENT"}]]
        if path.startswith("/affiliate_seller"):
            if body["create_time_ge"] <= T < body["create_time_lt"]:
                return [[{"id": "O1", "create_time": T, "status": "COMPLETED", "skus": []}]]
            return [[]]
        if path.endswith("shop_products/performance"):
            return [[{"id": "P1", "overall_performance": {}}], [{"id": "P2", "overall_performance": {}}]]
        if path.endswith("shop_videos/performance"):
            if params["account_type"] != "AFFILIATE_ACCOUNTS":
                return [[]]
            return [[{"id": "V1", "username": "creator_a", "views": 100, "gmv": {"amount": "20"},
                      "products": [{"id": "P1", "name": "Mist"}, {"id": "P2", "name": "Cream"}]}]]
        if path.endswith("shop_skus/performance"):
            return [[{"id": 11, "product_id": 1, "units_sold": 3}]]
        raise AssertionError(path)


@pytest.fixture
def ctx():
    db = Database(SqliteExecutor())
    db.migrate()
    db.migrate()
    yield Ctx(cfg=CFG, db=db, client=FakeClient(), shop_id="shop1", now=NOW)


def q(ctx, sql):
    return [tuple(r.values()) for r in ctx.db.x.execute(sql)]


def test_returns(ctx):
    sync_returns(ctx)
    assert q(ctx, "select id, payload->>'order_id' from returns_raw") == [("R1", "O1")]
    assert ctx.db.get_cursor("shop1", "returns") == NOW


def test_finance_statements_and_transactions_once(ctx):
    sync_finance(ctx)
    assert q(ctx, "select id from finance_statements order by id") == [("S1",), ("S2",)]
    assert q(ctx, "select id, statement_id from finance_transactions order by id") == [
        ("S1-A1", "S1"), ("S1-T1", "S1"), ("S2-A1", "S2"), ("S2-T1", "S2")
    ]
    n_calls = len(ctx.client.calls)
    sync_finance(ctx)  # second run: statements refreshed, transactions not refetched
    assert all("statement_transactions" not in c[0] for c in ctx.client.calls[n_calls:])


def test_affiliate_orders_initial_and_refresh(ctx):
    sync_affiliate_orders(ctx)
    assert q(ctx, "select id, payload->>'status' from affiliate_orders_raw") == [("O1", "COMPLETED")]
    assert ctx.db.get_cursor("shop1", "affiliate_orders_refresh") == NOW


def test_analytics_daily(ctx):
    sync_analytics(ctx)
    assert q(ctx, "select count(*), min(date), max(date) from analytics_shop_daily") == [
        (4, "2026-11-01", "2026-11-04")
    ]
    # product/SKU only up to latest_available_date (11-03)
    assert q(ctx, "select count(*), max(date) from analytics_product_daily") == [(6, "2026-11-03")]
    assert q(ctx, "select id, product_id, sku_id from analytics_sku_daily order by id limit 1") == [
        ("2026-11-01:11", "1", "11")
    ]


def test_analytics_content_videos_and_product_creators(ctx):
    sync_analytics_content(ctx)  # analytics not run yet -> skipped
    assert q(ctx, "select count(*) from analytics_video_daily") == [(0,)]
    sync_analytics(ctx)
    sync_analytics_content(ctx)
    # 11-01..11-03 (analytics cursor), 1 affiliate video per day
    assert q(ctx, "select count(*), min(date), max(date) from analytics_video_daily") == [(3, "2026-11-01", "2026-11-03")]
    assert q(ctx, "select username, product_id, product_name, video_gmv from v_video_products "
                  "where date='2026-11-01' order by product_id") == [
        ("creator_a", "P1", "Mist", 20.0), ("creator_a", "P2", "Cream", 20.0)
    ]
    # product detail for each product in analytics_product_daily (P1, P2) per day
    assert q(ctx, "select count(*) from analytics_product_detail_daily") == [(6,)]
    assert q(ctx, "select creator_name, gmv from v_product_top_creators where date='2026-11-01' and product_id='P1'") == [
        ("creator_P1", 9.5)
    ]
    assert q(ctx, "select content_type, content_id from v_product_top_contents where date='2026-11-01' and product_id='P2'") == [
        ("VIDEO", "V1")
    ]


def test_analytics_content_rereads_7_days_of_videos_but_3_of_detail(ctx):
    sync_analytics(ctx)
    sync_analytics_content(ctx)
    ctx.client.calls.clear()
    sync_analytics_content(ctx)  # cursor 11-03: videos from 10-27 (clamped by data), detail from 10-31
    video_days = {c[1]["start_date_ge"] for c in ctx.client.calls if c[0].endswith("shop_videos/performance")}
    detail_days = {c[1]["start_date_ge"] for c in ctx.client.calls if "/shop_products/P" in c[0]}
    assert min(video_days) == "2026-10-27" and max(video_days) == "2026-11-03"
    assert detail_days == {"2026-11-01", "2026-11-02", "2026-11-03"}  # 10-31 has no products
    assert ctx.db.get_cursor("shop1", "analytics_content").date().isoformat() == "2026-11-03"


def test_videos_published_to_dashboard_tables(ctx):
    sync_analytics(ctx)
    sync_analytics_content(ctx)
    assert q(ctx, "select date, video_id, gmv, views, sku_orders, units_sold from video_daily order by date") == [
        (f"2026-11-0{i}", "V1", 20.0, 100, 0, 0) for i in (1, 2, 3)
    ]
    assert q(ctx, "select video_id, username from videos") == [("V1", "creator_a")]
    assert q(ctx, "select product_id, name from products order by 1") == [("P1", "Mist"), ("P2", "Cream")]
    assert q(ctx, "select video_id, product_id from video_products order by 2") == [("V1", "P1"), ("V1", "P2")]
    assert q(ctx, "select date, videos from sync_log order by 1") == [(f"2026-11-0{i}", 1) for i in (1, 2, 3)]


def test_days_collected_before_dashboard_tables_are_backfilled(ctx):
    sync_analytics(ctx)
    sync_analytics_content(ctx)
    ctx.db.x.execute("delete from sync_log")
    ctx.db.x.execute("delete from video_daily")
    ctx.db.x.execute("insert into analytics_video_daily (id, shop_id, ingested_at, payload, date, video_id, username) "
                     "values ('2026-10-01:V9', 'shop1', 'x', '{\"views\": 7}', '2026-10-01', 'V9', 'old')")
    assert ctx.db.unpublished_video_days("shop1")[0] == "2026-10-01"
    sync_analytics_content(ctx)
    assert q(ctx, "select views from video_daily where date='2026-10-01'") == [(7,)]
    assert ctx.db.unpublished_video_days("shop1") == []
