"""CLI: python -m tts <command>

  migrate                     Cloudflare D1에 테이블/뷰 생성 (여러 번 실행해도 안전)
  authorize <auth_code>       최초 1회: 인증 코드를 토큰으로 교환해 DB에 저장
  sync [종류 ...]             데이터 증분 수집. 종류를 생략하면 기본 대상(제휴 주문 제외).
                              종류: orders returns finance affiliate_orders analytics analytics_content
  sync-orders                 sync orders 와 같음 (예전 명령)
"""

from __future__ import annotations

import logging
import sys

from .auth import exchange_auth_code
from .config import Config
from .db import D1Executor, Database
from .sync import run_sync
from .syncers import DEFAULT_ENTITIES


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not argv or argv[0] not in {"migrate", "authorize", "sync", "sync-orders"}:
        print(__doc__)
        return 1
    cfg = Config.from_env()
    db = Database(D1Executor(cfg.cf_account_id, cfg.cf_api_token, cfg.d1_database))
    try:
        cmd = argv[0]
        if cmd == "migrate":
            db.migrate()
            print("마이그레이션 완료")
        elif cmd == "authorize":
            if len(argv) != 2:
                print(__doc__)
                return 1
            db.migrate()
            tokens = exchange_auth_code(cfg, argv[1])
            db.save_tokens(cfg.app_key, tokens)
            print(f"토큰 저장 완료: seller={tokens.get('seller_name')} region={tokens.get('seller_base_region')}")
        else:
            entities = ["orders"] if cmd == "sync-orders" else (argv[1:] or DEFAULT_ENTITIES)
            db.migrate()
            return 0 if run_sync(cfg, db, entities) else 2
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
