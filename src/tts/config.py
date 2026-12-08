from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"환경변수 {name} 가 설정되지 않았습니다.")
    return value


PASSWORD_PLACEHOLDERS = ("[YOUR-DATABASE-PASSWORD]", "[YOUR-PASSWORD]")


def _database_url() -> str | None:
    """(이전용) Supabase DATABASE_URL. 비밀번호 자리표시자는 DB_PASSWORD 로 채움."""
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        return None
    for ph in PASSWORD_PLACEHOLDERS:
        if ph in url:
            return url.replace(ph, quote(_require("DB_PASSWORD"), safe=""))
    return url


@dataclass(frozen=True)
class Config:
    app_key: str
    app_secret: str
    cf_account_id: str
    cf_api_token: str
    d1_database: str
    backfill_days: int
    start_date: date
    supabase_url: str | None = None  # 토큰을 Supabase에서 D1로 옮길 때만 사용

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            app_key=_require("TTS_APP_KEY"),
            app_secret=_require("TTS_APP_SECRET"),
            cf_account_id=_require("CF_ACCOUNT_ID"),
            cf_api_token=_require("CF_API_TOKEN"),
            d1_database=os.environ.get("D1_DATABASE", "tiktok-shop-uk"),
            backfill_days=int(os.environ.get("BACKFILL_DAYS", "90")),
            # 주문 외 데이터(정산·반품·제휴·Analytics)의 첫 수집 시작일
            start_date=date.fromisoformat(os.environ.get("START_DATE", "2026-11-01")),
            supabase_url=_database_url(),
        )
