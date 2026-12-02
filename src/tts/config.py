from __future__ import annotations

import os
from dataclasses import dataclass


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"환경변수 {name} 가 설정되지 않았습니다.")
    return value


@dataclass(frozen=True)
class Config:
    app_key: str
    app_secret: str
    database_url: str
    backfill_days: int

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            app_key=_require("TTS_APP_KEY"),
            app_secret=_require("TTS_APP_SECRET"),
            database_url=_require("DATABASE_URL"),
            backfill_days=int(os.environ.get("BACKFILL_DAYS", "90")),
        )
