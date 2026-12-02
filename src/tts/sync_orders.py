"""Incremental order sync: TikTok Shop -> BigQuery `orders_raw`.

Uses update_time as the cursor so status changes (shipped, delivered,
cancelled, refunded...) overwrite the earlier copy of the same order.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .auth import get_access_token
from .bq import Warehouse
from .client import TikTokShopClient
from .config import Config

log = logging.getLogger(__name__)

ENTITY = "orders"
OVERLAP = timedelta(hours=1)  # re-read a little to catch late-indexed updates
WINDOW = timedelta(days=3)  # commit cursor after each window
BATCH = 500


def sync_orders(cfg: Config) -> None:
    token = get_access_token(cfg)
    wh = Warehouse(cfg)
    wh.ensure_schema()

    shops = TikTokShopClient(cfg.app_key, cfg.app_secret, token).get_authorized_shops()
    if not shops:
        raise RuntimeError("권한이 부여된 샵이 없습니다.")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    for shop in shops:
        shop_id = str(shop["id"])
        client = TikTokShopClient(cfg.app_key, cfg.app_secret, token, shop_cipher=shop["cipher"])
        cursor = wh.get_cursor(shop_id, ENTITY)
        start = (cursor - OVERLAP) if cursor else now - timedelta(days=cfg.backfill_days)
        log.info("샵 %s (%s): %s 이후 업데이트된 주문 수집", shop.get("name"), shop_id, start)

        while start < now:
            end = min(start + WINDOW, now)
            total, buf = 0, []
            for order in client.search_orders(int(start.timestamp()), int(end.timestamp())):
                buf.append(order)
                if len(buf) >= BATCH:
                    total += wh.upsert_raw("orders_raw", shop_id, buf)
                    buf = []
            total += wh.upsert_raw("orders_raw", shop_id, buf)
            wh.set_cursor(shop_id, ENTITY, end)
            log.info("  %s ~ %s: %d건", start, end, total)
            start = end
