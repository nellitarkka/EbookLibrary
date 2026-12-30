"""Login gate: no database needed (only open paths and redirects are exercised)."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from shelf.web import auth  # noqa: E402
from shelf.web.app import app  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SHELF_ADMIN_PASSWORD", "s3cret")
    monkeypatch.delenv("SHELF_SECRET_KEY", raising=False)
    return TestClient(app, follow_redirects=False)


def test_pages_redirect_to_login(client):
    r = client.get("/works?q=x")
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/works%3Fq%3Dx"
    assert client.post("/quality/run").status_code == 401


def test_open_paths(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/login").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_wrong_password(client):
    r = client.post("/login", data={"password": "nope", "next": "/"})
    assert r.status_code == 401 and auth.COOKIE not in r.cookies


def test_login_sets_cookie_and_rejects_offsite_next(client):
    r = client.post("/login", data={"password": "s3cret", "next": "//evil.example"})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert auth.valid_token(r.cookies[auth.COOKIE])


def test_tokens(monkeypatch):
    monkeypatch.delenv("SHELF_SECRET_KEY", raising=False)
    monkeypatch.setenv("SHELF_ADMIN_PASSWORD", "a")
    t = auth.make_token(now=1000)
    assert auth.valid_token(t, now=1001)
    assert not auth.valid_token(t, now=1000 + auth.MAX_AGE + 1)
    assert not auth.valid_token(t[:-1] + ("0" if t[-1] != "0" else "1"), now=1001)
    monkeypatch.setenv("SHELF_ADMIN_PASSWORD", "b")  # password change invalidates sessions
    assert not auth.valid_token(t, now=1001)


def test_disabled_without_password(monkeypatch):
    monkeypatch.delenv("SHELF_ADMIN_PASSWORD", raising=False)
    assert not auth.enabled() and not auth.check_password("")
