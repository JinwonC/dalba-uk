"""Runs the selected syncers for every authorized shop.

A failure in one entity is logged and the others still run; the process
exits non-zero at the end if anything failed.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from .auth import get_access_token
from .client import TikTokShopClient
from .config import Config
from .db import Database
from .syncers import SYNCERS, Ctx

log = logging.getLogger(__name__)


def run_sync(cfg: Config, db: Database, entities: list[str]) -> bool:
    unknown = [e for e in entities if e not in SYNCERS]
    if unknown:
        raise ValueError(f"알 수 없는 데이터 종류: {unknown}. 가능: {list(SYNCERS)}")

    token = get_access_token(cfg, db)
    shops = TikTokShopClient(cfg.app_key, cfg.app_secret, token).get_authorized_shops()
    if not shops:
        raise RuntimeError("권한이 부여된 샵이 없습니다.")

    ok = True
    for shop in shops:
        shop_id = str(shop["id"])
        ctx = Ctx(
            cfg=cfg,
            db=db,
            client=TikTokShopClient(cfg.app_key, cfg.app_secret, token, shop_cipher=shop["cipher"]),
            shop_id=shop_id,
            now=datetime.now(timezone.utc).replace(microsecond=0),
        )
        for entity in entities:
            log.info("샵 %s (%s): %s 수집 시작", shop.get("name"), shop_id, entity)
            try:
                SYNCERS[entity](ctx)
            except Exception:
                ok = False
                log.exception("샵 %s: %s 수집 실패", shop_id, entity)
    return ok
