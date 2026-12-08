"""Storage tests on SQLite (same SQL dialect as Cloudflare D1)."""

from datetime import datetime, timezone

import pytest

from tts import db as dbmod
from tts.db import Database, SqliteExecutor


@pytest.fixture
def db():
    d = Database(SqliteExecutor())
    d.migrate()
    d.migrate()  # idempotent
    return d


def rows(d, sql):
    return [tuple(r.values()) for r in d.x.execute(sql)]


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
    assert rows(db, "SELECT id, payload ->> '$.status', update_time FROM orders_raw") == [
        ("A", "DELIVERED", "1970-01-01 00:03:20")
    ]


def test_duplicates_within_one_batch_and_unicode(db):
    db.upsert_raw("orders_raw", "shop1", [_order("A", 100, "X"), _order("A", 200, "Y"), {**_order("B", 1, "Z"), "note": "£ 한글"}])
    assert rows(db, "SELECT id, payload ->> '$.status' FROM orders_raw ORDER BY id") == [("A", "Y"), ("B", "Z")]
    assert rows(db, "SELECT payload ->> '$.note' FROM orders_raw WHERE id='B'") == [("£ 한글",)]


def test_large_upsert_is_split_into_batches(db, monkeypatch):
    monkeypatch.setattr(dbmod, "MAX_BATCH_BYTES", 2000)
    calls = []
    orig = db.x.execute
    db.x.execute = lambda sql, params=None: (calls.append(sql), orig(sql, params))[1]
    db.upsert_raw("orders_raw", "shop1", [_order(f"O{i}", i, "S") for i in range(50)])
    assert len(calls) > 1
    assert rows(db, "SELECT count(*) FROM orders_raw") == [(50,)]


def test_view_flattens_line_items(db):
    db.upsert_raw("orders_raw", "shop1", [_order("A", 100, "DELIVERED", "12.50")])
    assert rows(db, "SELECT line_item_id, currency, order_total FROM v_order_lines ORDER BY 1") == [
        ("L1", "GBP", 12.5), ("L2", "GBP", 12.5)
    ]


def test_tokens_and_cursor_roundtrip(db):
    assert db.load_tokens("k") is None
    db.save_tokens("k", {"access_token": "a"})
    db.save_tokens("k", {"access_token": "b"})
    assert db.load_tokens("k") == {"access_token": "b"}
    ts = datetime(2026, 1, 1, 3, 4, 5, tzinfo=timezone.utc)
    db.set_cursor("shop1", "orders", ts)
    assert db.get_cursor("shop1", "orders") == ts


def test_rejects_bad_identifiers(db):
    with pytest.raises(ValueError):
        db.upsert("orders_raw; drop table x", [{"id": "1", "shop_id": "s", "create_time": None, "update_time": None, "payload": {}}])
