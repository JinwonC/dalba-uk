"""Access/refresh token handling. Tokens are stored in the auth_tokens table (D1)."""

from __future__ import annotations

import time

import requests

from .config import Config
from .db import Database

AUTH_BASE = "https://auth.tiktok-shops.com"
REFRESH_MARGIN_SECONDS = 24 * 3600  # refresh if access token expires within a day


def _token_request(path: str, params: dict) -> dict:
    resp = requests.get(f"{AUTH_BASE}{path}", params=params, timeout=30)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != 0:
        raise RuntimeError(f"토큰 요청 실패: {body.get('code')} {body.get('message')}")
    return body["data"]


def exchange_auth_code(cfg: Config, auth_code: str) -> dict:
    return _token_request(
        "/api/v2/token/get",
        {
            "app_key": cfg.app_key,
            "app_secret": cfg.app_secret,
            "auth_code": auth_code,
            "grant_type": "authorized_code",
        },
    )


def refresh(cfg: Config, refresh_token: str) -> dict:
    return _token_request(
        "/api/v2/token/refresh",
        {
            "app_key": cfg.app_key,
            "app_secret": cfg.app_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )


def _import_from_supabase(cfg: Config) -> dict | None:
    """One-time move: read the token set saved by the old Supabase setup."""
    if not cfg.supabase_url:
        return None
    import psycopg  # only needed for this migration step

    with psycopg.connect(cfg.supabase_url, prepare_threshold=None) as conn:
        row = conn.execute("SELECT data FROM tiktok.auth_tokens WHERE app_key = %s", (cfg.app_key,)).fetchone()
    return row[0] if row else None


def get_access_token(cfg: Config, db: Database) -> str:
    tokens = db.load_tokens(cfg.app_key)
    if tokens is None:
        tokens = _import_from_supabase(cfg)
        if tokens is not None:
            db.save_tokens(cfg.app_key, tokens)
    if tokens is None:
        raise RuntimeError("저장된 토큰이 없습니다. 먼저 `python -m tts authorize <auth_code>` 를 실행하세요.")
    if tokens["access_token_expire_in"] - time.time() < REFRESH_MARGIN_SECONDS:
        tokens = refresh(cfg, tokens["refresh_token"])
        db.save_tokens(cfg.app_key, tokens)
    return tokens["access_token"]
