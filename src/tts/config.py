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


def _database_url() -> str:
    """DATABASE_URL as copied from Supabase; if it still has the password
    placeholder, fill it from DB_PASSWORD (URL-encoded, so special chars are safe)."""
    url = _require("DATABASE_URL").strip()
    for ph in PASSWORD_PLACEHOLDERS:
        if ph in url:
            return url.replace(ph, quote(_require("DB_PASSWORD"), safe=""))
    return url


@dataclass(frozen=True)
class Config:
    app_key: str
    app_secret: str
    database_url: str
    backfill_days: int
    start_date: date

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            app_key=_require("TTS_APP_KEY"),
            app_secret=_require("TTS_APP_SECRET"),
            database_url=_database_url(),
            backfill_days=int(os.environ.get("BACKFILL_DAYS", "90")),
            # 주문 외 데이터(정산·반품·제휴·Analytics)의 첫 수집 시작일
            start_date=date.fromisoformat(os.environ.get("START_DATE", "2026-11-01")),
        )
