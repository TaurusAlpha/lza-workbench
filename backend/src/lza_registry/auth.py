"""Administrator password bootstrap and cookie-backed web sessions."""

import argparse
import sys
from datetime import UTC, datetime, timedelta
from getpass import getpass
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field
from sqlalchemy import Engine, delete, inspect
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.db import RegistrySession, registry_engine
from lza_registry.models import Administrator, WebSession

COOKIE = "__Host-lza_session"
SESSION_TTL = timedelta(hours=8)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LIMIT = 8
password_hasher = PasswordHasher(type=Type.ID)
router = APIRouter(prefix="/api/v1/auth")
session_cookie = APIKeyCookie(name=COOKIE, auto_error=False)


class Login(BaseModel, extra="forbid"):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024, repr=False)


class SessionInfo(BaseModel):
    username: str
    expires_at: datetime


def require_csrf(request: Request) -> None:
    # Cross-origin scripts cannot set this header without a permitted CORS preflight.
    if request.headers.get("X-Registry-CSRF") != "1" or request.headers.get("Sec-Fetch-Site") in {
        "cross-site",
        "same-site",
    }:
        raise HTTPException(403, "Request verification failed")


def credential_hash(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def require_admin(
    request: Request,
    response: Response,
    session: RegistrySession,
    credential: Annotated[str | None, Depends(session_cookie)],
) -> WebSession:
    current = None
    if credential and "authorization" not in request.headers:
        current = session.get(WebSession, credential_hash(credential))
    if current is None or current.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Sign in required")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        require_csrf(request)
    response.headers["Cache-Control"] = "no-store"
    return current


@router.post("/login", dependencies=[Depends(require_csrf)], operation_id="login")
def login(
    body: Login, request: Request, response: Response, session: RegistrySession
) -> SessionInfo:
    admin = session.get(Administrator, 1, with_for_update=True)
    if admin is None:
        raise HTTPException(401, "Sign-in failed")
    now = datetime.now(UTC)
    if admin.window_started_at is None or now - admin.window_started_at >= LOGIN_WINDOW:
        admin.window_started_at = now
        admin.failed_attempts = 0
    if admin.failed_attempts >= LOGIN_LIMIT:
        remaining = int((admin.window_started_at + LOGIN_WINDOW - now).total_seconds()) + 1
        raise HTTPException(
            429, "Sign-in temporarily unavailable", headers={"Retry-After": str(remaining)}
        )
    try:
        valid = password_hasher.verify(admin.password_hash, body.password)
    except VerificationError:
        valid = False
    if not valid or body.username != admin.username:
        admin.failed_attempts += 1
        session.commit()
        raise HTTPException(401, "Sign-in failed")
    admin.failed_attempts = 0
    if password_hasher.check_needs_rehash(admin.password_hash):
        admin.password_hash = password_hasher.hash(body.password)
    previous = request.cookies.get(COOKIE)
    session.execute(delete(WebSession).where(WebSession.expires_at <= now))
    if previous:
        session.execute(
            delete(WebSession).where(WebSession.credential_hash == credential_hash(previous))
        )
    credential = token_urlsafe(32)
    expires_at = now + SESSION_TTL
    session.add(WebSession(credential_hash=credential_hash(credential), expires_at=expires_at))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        COOKIE,
        credential,
        max_age=int(SESSION_TTL.total_seconds()),
        secure=True,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return SessionInfo(username=admin.username, expires_at=expires_at)


@router.get("/session", operation_id="getSession")
def current_session(
    response: Response,
    session: RegistrySession,
    current: Annotated[WebSession, Depends(require_admin)],
) -> SessionInfo:
    admin = session.get(Administrator, 1)
    assert admin is not None
    response.headers["Cache-Control"] = "no-store"
    return SessionInfo(username=admin.username, expires_at=current.expires_at)


@router.post("/logout", status_code=204, operation_id="logout")
def logout(
    response: Response,
    session: RegistrySession,
    current: Annotated[WebSession, Depends(require_admin)],
) -> None:
    session.delete(current)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def bootstrap_admin(
    session: Session, username: str, password: str, *, allow_short_password: bool = False
) -> bool:
    min_length = 1 if allow_short_password else 16
    if not 1 <= len(username) <= 128 or not min_length <= len(password) <= 1024:
        raise ValueError(f"Use a username and a password of {min_length}–1024 characters.")
    statement = (
        insert(Administrator)
        .values(id=1, username=username, password_hash=password_hasher.hash(password))
        .on_conflict_do_nothing()
        .returning(Administrator.id)
    )
    created = session.scalar(statement) is not None
    session.commit()
    return created


def require_web_auth_schema(engine: Engine) -> None:
    """Detect a database created before Web authentication was added to the baseline."""
    schema = inspect(engine)
    if not all(schema.has_table(model.__tablename__) for model in (Administrator, WebSession)):
        raise RuntimeError(
            "Registry database is missing the Web authentication tables. "
            "Use a fresh database initialized with the current baseline. "
            "For a disposable local Registry only, make reset erases the database and bootstraps "
            "a new administrator."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the Registry administrator.")
    parser.add_argument("--allow-short-password", action="store_true", help="Local development only.")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("Bootstrap requires an interactive terminal.")
    engine = registry_engine()
    try:
        try:
            require_web_auth_schema(engine)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from None
        with Session(engine) as session:
            if session.get(Administrator, 1) is not None:
                raise SystemExit("Administrator already exists.")
            username = input("Administrator username: ").strip()
            password = getpass("Administrator password: ")
            if password != getpass("Confirm password: "):
                raise SystemExit("Passwords do not match.")
            try:
                created = bootstrap_admin(
                    session, username, password, allow_short_password=args.allow_short_password
                )
            except ValueError as exc:
                raise SystemExit(str(exc)) from None
            if not created:
                raise SystemExit("Administrator already exists.")
            print("Administrator created.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
