from tts.config import _database_url

BASE = "postgresql://postgres.ref:{}@aws-1-us-west-2.pooler.supabase.com:5432/postgres"


def test_fills_placeholder_with_encoded_password(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", BASE.format("[YOUR-DATABASE-PASSWORD]"))
    monkeypatch.setenv("DB_PASSWORD", "p@ss/w#rd:1")
    assert _database_url() == BASE.format("p%40ss%2Fw%23rd%3A1")


def test_full_url_used_as_is(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", BASE.format("plain"))
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    assert _database_url() == BASE.format("plain")
