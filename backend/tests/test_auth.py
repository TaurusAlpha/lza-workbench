"""Verify password bootstrap, CSRF, session revocation and login throttling."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from lza_registry.auth import COOKIE, LOGIN_LIMIT, bootstrap_admin
from lza_registry.main import app
from lza_registry.models import Administrator, WebSession

AUTH = "/api/v1/auth"
CSRF = {"X-Registry-CSRF": "1"}
LOGIN = {"username": "test-admin", "password": "synthetic-test-password-123"}


def test_web_login_csrf_and_logout(database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(app, base_url="https://testserver") as browser:
        with Session(app.state.engine) as session:
            assert bootstrap_admin(session, **LOGIN)
            assert not bootstrap_admin(session, "replacement", "synthetic-replacement-password")
            assert session.scalar(select(Administrator.password_hash)).startswith("$argon2id$")
        assert browser.get("/api/v1/customers").status_code == 401
        assert browser.post(f"{AUTH}/login", json=LOGIN).status_code == 403
        cross_site = CSRF | {"Sec-Fetch-Site": "cross-site"}
        assert browser.post(f"{AUTH}/login", json=LOGIN, headers=cross_site).status_code == 403
        logged_in = browser.post(f"{AUTH}/login", json=LOGIN, headers=CSRF)
        assert logged_in.status_code == 200
        cookie = logged_in.headers["set-cookie"]
        for attribute in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            assert attribute in cookie
        assert browser.get(f"{AUTH}/session").json()["username"] == LOGIN["username"]
        assert browser.get("/api/v1/customers").status_code == 200
        assert browser.post("/api/v1/workers", json={"display_name": "new"}).status_code == 403
        assert browser.post(f"{AUTH}/logout", headers=cross_site).status_code == 403
        credential = browser.cookies.get(COOKIE)
        assert browser.post(f"{AUTH}/logout", headers=CSRF).status_code == 204
        browser.cookies.clear()
        assert (
            browser.get(f"{AUTH}/session", headers={"Cookie": f"{COOKIE}={credential}"}).status_code
            == 401
        )


def test_login_limit_and_generic_errors(database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(app, base_url="https://testserver", headers=CSRF) as browser:
        with Session(app.state.engine) as session:
            assert bootstrap_admin(session, **LOGIN)

        for index in range(LOGIN_LIMIT):
            attempt = LOGIN | ({"username": "unknown"} if index % 2 else {"password": "incorrect"})
            result = browser.post(f"{AUTH}/login", json=attempt)
            assert result.status_code == 401 and result.json() == {"detail": "Sign-in failed"}
        blocked = browser.post(f"{AUTH}/login", json=LOGIN)
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
        with app.state.engine.begin() as connection:
            connection.execute(
                update(Administrator).values(
                    window_started_at=datetime.now(UTC) - timedelta(hours=1)
                )
            )
        assert browser.post(f"{AUTH}/login", json=LOGIN).status_code == 200


def test_expired_session_is_rejected(client):
    with app.state.engine.begin() as connection:
        connection.execute(
            update(WebSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert client.get(f"{AUTH}/session").status_code == 401
    assert client.get("/api/v1/customers").status_code == 401
