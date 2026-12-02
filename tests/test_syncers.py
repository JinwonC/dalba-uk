"""End-to-end syncer tests with a fake TikTok client against a real Postgres.
Skipped unless TEST_DATABASE_URL is set."""

import os
from datetime import date, datetime, timezone

import pytest

from tts.config import Config
from tts.db import Database
from tts.syncers import Ctx, sync_affiliate_orders, sync_analytics, sync_finance, sync_returns

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

NOW = datetime(2026, 11, 5, 12, tzinfo=timezone.utc)
CFG = Config("k", "s", "", 90, date(2026, 11, 1))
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
        if path.endswith("shop_skus/performance"):
            return [[{"id": 11, "product_id": 1, "units_sold": 3}]]
        raise AssertionError(path)


@pytest.fixture
def ctx():
    db = Database(URL)
    db.conn.execute("DROP SCHEMA IF EXISTS tiktok CASCADE")
    db.migrate()
    db.migrate()
    yield Ctx(cfg=CFG, db=db, client=FakeClient(), shop_id="shop1", now=NOW)
    db.close()


def q(ctx, sql):
    return ctx.db.conn.execute(sql).fetchall()


def test_returns(ctx):
    sync_returns(ctx)
    assert q(ctx, "select id, payload->>'order_id' from tiktok.returns_raw") == [("R1", "O1")]
    assert ctx.db.get_cursor("shop1", "returns") == NOW


def test_finance_statements_and_transactions_once(ctx):
    sync_finance(ctx)
    assert q(ctx, "select id from tiktok.finance_statements order by id") == [("S1",), ("S2",)]
    assert q(ctx, "select id, statement_id from tiktok.finance_transactions order by id") == [
        ("S1-A1", "S1"), ("S1-T1", "S1"), ("S2-A1", "S2"), ("S2-T1", "S2")
    ]
    n_calls = len(ctx.client.calls)
    sync_finance(ctx)  # second run: statements refreshed, transactions not refetched
    assert all("statement_transactions" not in c[0] for c in ctx.client.calls[n_calls:])


def test_affiliate_orders_initial_and_refresh(ctx):
    sync_affiliate_orders(ctx)
    assert q(ctx, "select id, payload->>'status' from tiktok.affiliate_orders_raw") == [("O1", "COMPLETED")]
    assert ctx.db.get_cursor("shop1", "affiliate_orders_refresh") == NOW


def test_analytics_daily(ctx):
    sync_analytics(ctx)
    assert q(ctx, "select count(*), min(date), max(date) from tiktok.analytics_shop_daily") == [
        (4, date(2026, 11, 1), date(2026, 11, 4))
    ]
    # product/SKU only up to latest_available_date (11-03)
    assert q(ctx, "select count(*), max(date) from tiktok.analytics_product_daily") == [(6, date(2026, 11, 3))]
    assert q(ctx, "select id, product_id, sku_id from tiktok.analytics_sku_daily order by id limit 1") == [
        ("2026-11-01:11", "1", "11")
    ]
