"""TikTok Shop Open API (202309+) request signing.

Algorithm (from the Partner Center docs):
1. Take all query params except `sign` and `access_token`, sort by key.
2. Concatenate them as `{key}{value}`.
3. Prefix with the request path.
4. If the body is not multipart/form-data, append the raw body string.
5. Wrap the result with app_secret on both sides.
6. HMAC-SHA256 with app_secret as the key, hex-encoded.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Mapping

EXCLUDED_KEYS = {"sign", "access_token"}


def build_sign(
    path: str,
    params: Mapping[str, object],
    app_secret: str,
    body: str = "",
    content_type: str = "application/json",
) -> str:
    items = sorted((k, v) for k, v in params.items() if k not in EXCLUDED_KEYS)
    concatenated = "".join(f"{k}{v}" for k, v in items)
    payload = path + concatenated
    if body and not content_type.startswith("multipart/form-data"):
        payload += body
    wrapped = f"{app_secret}{payload}{app_secret}"
    return hmac.new(app_secret.encode(), wrapped.encode(), hashlib.sha256).hexdigest()
