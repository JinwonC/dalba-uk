"""Access/refresh token handling.

Tokens live in GCP Secret Manager as a JSON blob. Each refresh adds a new
secret version, so the latest version is always the current token set.
"""

from __future__ import annotations

import json
import time

import requests
from google.cloud import secretmanager

from .config import Config

AUTH_BASE = "https://auth.tiktok-shops.com"
REFRESH_MARGIN_SECONDS = 24 * 3600  # refresh if access token expires within a day


class TokenStore:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = secretmanager.SecretManagerServiceClient()
        self.secret_path = f"projects/{cfg.gcp_project}/secrets/{cfg.token_secret_id}"

    def load(self) -> dict:
        resp = self.client.access_secret_version(name=f"{self.secret_path}/versions/latest")
        return json.loads(resp.payload.data.decode())

    def save(self, tokens: dict) -> None:
        self.client.add_secret_version(
            parent=self.secret_path,
            payload={"data": json.dumps(tokens).encode()},
        )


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


def get_access_token(cfg: Config, store: TokenStore | None = None) -> str:
    store = store or TokenStore(cfg)
    tokens = store.load()
    if tokens["access_token_expire_in"] - time.time() < REFRESH_MARGIN_SECONDS:
        tokens = refresh(cfg, tokens["refresh_token"])
        store.save(tokens)
    return tokens["access_token"]
