import hashlib
import hmac

from tts.signer import build_sign


def _expected(secret: str, s: str) -> str:
    return hmac.new(secret.encode(), f"{secret}{s}{secret}".encode(), hashlib.sha256).hexdigest()


def test_sorts_params_and_excludes_sign_and_token():
    sign = build_sign(
        "/order/202309/orders/search",
        {"timestamp": 1700000000, "app_key": "abc", "sign": "x", "access_token": "y", "shop_cipher": "C1"},
        "secret",
    )
    assert sign == _expected("secret", "/order/202309/orders/searchapp_keyabcshop_cipherC1timestamp1700000000")


def test_appends_json_body():
    body = '{"update_time_ge":1}'
    sign = build_sign("/p", {"app_key": "a"}, "s", body)
    assert sign == _expected("s", "/papp_keya" + body)


def test_skips_multipart_body():
    sign = build_sign("/p", {"app_key": "a"}, "s", "BODY", content_type="multipart/form-data; boundary=x")
    assert sign == _expected("s", "/papp_keya")
