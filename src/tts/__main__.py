"""CLI: python -m tts <command>

  sync-orders           주문 증분 수집 -> BigQuery
  authorize <auth_code> 최초 1회: 인증 코드를 토큰으로 교환해 Secret Manager에 저장
"""

from __future__ import annotations

import logging
import sys

from .auth import TokenStore, exchange_auth_code
from .config import Config
from .sync_orders import sync_orders


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not argv:
        print(__doc__)
        return 1
    cfg = Config.from_env()
    cmd = argv[0]
    if cmd == "sync-orders":
        sync_orders(cfg)
    elif cmd == "authorize" and len(argv) == 2:
        tokens = exchange_auth_code(cfg, argv[1])
        TokenStore(cfg).save(tokens)
        print(f"토큰 저장 완료: seller={tokens.get('seller_name')} region={tokens.get('seller_base_region')}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
