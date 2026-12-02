from __future__ import annotations

import json
import time
from typing import Any, Iterator

import requests

from .signer import build_sign

API_BASE = "https://open-api.tiktokglobalshop.com"
RETRY_STATUS = {429, 500, 502, 503, 504}


class TikTokShopError(RuntimeError):
    def __init__(self, code: int, message: str, request_id: str | None):
        super().__init__(f"[{code}] {message} (request_id={request_id})")
        self.code = code


class TikTokShopClient:
    def __init__(self, app_key: str, app_secret: str, access_token: str, shop_cipher: str | None = None):
        self.app_key = app_key
        self.app_secret = app_secret
        self.access_token = access_token
        self.shop_cipher = shop_cipher
        self.session = requests.Session()

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        shop_scoped: bool = True,
        max_retries: int = 5,
    ) -> dict:
        query: dict[str, Any] = {k: v for k, v in (params or {}).items() if v is not None}
        query["app_key"] = self.app_key
        if shop_scoped:
            if not self.shop_cipher:
                raise ValueError("shop_cipher 가 필요합니다.")
            query["shop_cipher"] = self.shop_cipher
        body_str = json.dumps(body, separators=(",", ":")) if body is not None else ""

        for attempt in range(max_retries):
            query["timestamp"] = int(time.time())
            query["sign"] = build_sign(path, query, self.app_secret, body_str)
            resp = self.session.request(
                method,
                f"{API_BASE}{path}",
                params=query,
                data=body_str or None,
                headers={
                    "Content-Type": "application/json",
                    "x-tts-access-token": self.access_token,
                },
                timeout=60,
            )
            if resp.status_code in RETRY_STATUS and attempt < max_retries - 1:
                time.sleep(2**attempt)
                continue
            try:
                payload = resp.json()
            except ValueError:
                resp.raise_for_status()
                raise
            if not resp.ok and payload.get("code") in (None, 0):
                resp.raise_for_status()
            if payload.get("code") != 0:
                raise TikTokShopError(payload.get("code"), payload.get("message"), payload.get("request_id"))
            return payload.get("data") or {}
        raise RuntimeError("unreachable")

    # ---- endpoints -------------------------------------------------------

    def get_authorized_shops(self) -> list[dict]:
        data = self.request("GET", "/authorization/202309/shops", shop_scoped=False)
        return data.get("shops", [])

    def paginate(
        self,
        method: str,
        path: str,
        list_key: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        on_page: Any = None,
    ) -> Iterator[dict]:
        """Follow next_page_token and yield every item under data[list_key].

        on_page, if given, is called with each page's full `data` dict.
        """
        page_token: str | None = None
        while True:
            data = self.request(method, path, params={**(params or {}), "page_token": page_token}, body=body)
            if on_page:
                on_page(data)
            yield from data.get(list_key) or []
            page_token = data.get("next_page_token")
            if not page_token:
                break

    def search_orders(self, update_time_ge: int, update_time_lt: int, page_size: int = 100) -> Iterator[dict]:
        """Yield every order updated in [update_time_ge, update_time_lt)."""
        return self.paginate(
            "POST",
            "/order/202309/orders/search",
            "orders",
            params={"page_size": page_size, "sort_field": "update_time", "sort_order": "ASC"},
            body={"update_time_ge": update_time_ge, "update_time_lt": update_time_lt},
        )
