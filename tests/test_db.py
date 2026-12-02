"""Integration test against a real Postgres. Skipped unless TEST_DATABASE_URL is set."""

import os
from datetime import datetime, timezone

import pytest

from tts.db import Database

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def db():
    d = Database(URL)
    d.conn.execute("DROP SCHEMA IF EXISTS tiktok CASCADE")
    d.migrate()
    d.migrate()  # idempotent
    yield d
    d.close()


def _order(oid, update_time, status, price="10.00"):
    return {
        "id": oid,
        "create_time": 1700000000,
        "update_time": update_time,
        "status": status,
        "payment": {"currency": "GBP", "total_amount": price},
        "line_items": [{"id": "L1", "sku_id": "S1", "sale_price": price}, {"id": "L2", "sku_id": "S2", "sale_price": "1"}],
    }


def test_upsert_keeps_latest_and_ignores_stale(db):
    db.upsert_raw("orders_raw", "shop1", [_order("A", 100, "AWAITING_SHIPMENT")])
    db.upsert_raw("orders_raw", "shop1", [_order("A", 200, "DELIVERED")])
    db.upsert_raw("orders_raw", "shop1", [_order("A", 150, "IN_TRANSIT")])  # stale, ignored
    rows = db.conn.execute("SELECT id, payload->>'status' FROM tiktok.orders_raw").fetchall()
    assert rows == [("A", "DELIVERED")]


def test_view_flattens_line_items(db):
    db.upsert_raw("orders_raw", "shop1", [_order("A", 100, "DELIVERED", "12.50")])
    rows = db.conn.execute(
        "SELECT line_item_id, currency, order_total FROM tiktok.v_order_lines ORDER BY 1"
    ).fetchall()
    assert [r[0] for r in rows] == ["L1", "L2"]
    assert rows[0][1] == "GBP" and str(rows[0][2]) == "12.50"


def test_tokens_and_cursor_roundtrip(db):
    assert db.load_tokens("k") is None
    db.save_tokens("k", {"access_token": "a"})
    db.save_tokens("k", {"access_token": "b"})
    assert db.load_tokens("k") == {"access_token": "b"}
    ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db.set_cursor("shop1", "orders", ts)
    assert db.get_cursor("shop1", "orders") == ts
