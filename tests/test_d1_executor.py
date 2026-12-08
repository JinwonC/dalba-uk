"""D1Executor against a fake Cloudflare API (no network)."""

import json

import pytest

from tts.db import D1Executor


class FakeResp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.ok = status < 400
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def calls(monkeypatch):
    log = []
    state = {"created": False, "fail_once": True}

    def request(self, method, url, timeout=None, params=None, json=None):
        log.append((method, url, params, json))
        if url.endswith("/d1/database") and method == "GET":
            return FakeResp(200, {"success": True, "result": [{"name": "other", "uuid": "x"}]})
        if url.endswith("/d1/database") and method == "POST":
            state["created"] = True
            return FakeResp(200, {"success": True, "result": {"uuid": "db-123", "name": json["name"]}})
        if url.endswith("/query"):
            if state["fail_once"]:
                state["fail_once"] = False
                return FakeResp(429, {"success": False, "errors": [{"message": "rate"}]})
            if "boom" in json["sql"]:
                return FakeResp(400, {"success": False, "errors": [{"code": 7500, "message": "syntax error"}]})
            return FakeResp(200, {"success": True, "result": [{"results": [{"a": 1}], "success": True, "meta": {}}]})
        raise AssertionError(url)

    monkeypatch.setattr("requests.Session.request", request)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return log


def test_creates_database_in_western_europe_and_queries(calls):
    x = D1Executor("acct", "tok", "tiktok-shop-uk")
    assert x.database_id == "db-123"
    post = [c for c in calls if c[0] == "POST" and c[1].endswith("/d1/database")][0]
    assert post[3] == {"name": "tiktok-shop-uk", "primary_location_hint": "weur"}
    assert x.execute("SELECT 1 AS a", [1]) == [{"a": 1}]  # first call 429 -> retried
    q = [c for c in calls if c[1].endswith("/query")][-1]
    assert q[1] == "https://api.cloudflare.com/client/v4/accounts/acct/d1/database/db-123/query"
    assert q[3] == {"sql": "SELECT 1 AS a", "params": [1]}


def test_errors_are_raised_with_message(calls):
    x = D1Executor("acct", "tok", "tiktok-shop-uk")
    x.execute("SELECT 1")
    with pytest.raises(RuntimeError, match="syntax error"):
        x.execute("boom")


def test_wrong_account_id_falls_back_to_the_tokens_only_account(monkeypatch):
    def request(self, method, url, timeout=None, params=None, json=None):
        if "/accounts/bad/" in url:
            return FakeResp(404, {"success": False, "errors": [{"code": 7003, "message": "Could not route"}]})
        if url.endswith("/client/v4/accounts"):
            return FakeResp(200, {"success": True, "result": [{"id": "good", "name": "dalba"}]})
        if url.endswith("/accounts/good/d1/database") and method == "GET":
            return FakeResp(200, {"success": True, "result": [{"name": "tiktok-shop-uk", "uuid": "db-9"}]})
        raise AssertionError(url)

    monkeypatch.setattr("requests.Session.request", request)
    x = D1Executor("bad", "tok", "tiktok-shop-uk")
    assert x.database_id == "db-9"
    assert x.query_url.endswith("/accounts/good/d1/database/db-9/query")
