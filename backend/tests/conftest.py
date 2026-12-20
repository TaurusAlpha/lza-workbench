"""Provision an isolated PostgreSQL database and authenticated API client."""

import os
from collections.abc import Iterator
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from lza_registry.auth import bootstrap_admin
from lza_registry.main import app


@pytest.fixture
def database_url() -> Iterator[str]:
    maintenance_url = os.environ.get("REGISTRY_TEST_POSTGRES_URL")
    if not maintenance_url:
        pytest.fail("Set REGISTRY_TEST_POSTGRES_URL to the test server's postgres database")

    url = make_url(maintenance_url)
    if url.database != "postgres" or "dbname" in url.query or "service" in url.query:
        pytest.fail("REGISTRY_TEST_POSTGRES_URL must target the postgres maintenance database")

    database = f"registry_test_{uuid4().hex}"
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(hide_password=False),
        autocommit=True,
    ) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            database_url = url.set(database=database).render_as_string(hide_password=False)
            config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
            with pytest.MonkeyPatch.context() as env:
                env.setenv("DATABASE_URL", database_url)
                command.upgrade(config, "head")
            yield database_url
        finally:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))


@pytest.fixture
def client(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", database_url)
    password = token_urlsafe(24)
    with TestClient(app, base_url="https://testserver", headers={"X-Registry-CSRF": "1"}) as client:
        with Session(app.state.engine) as session:
            assert bootstrap_admin(session, "admin", password)
        response = client.post("/api/v1/auth/login", json={"username": "admin", "password": password})
        assert response.status_code == 200
        yield client


@pytest.fixture
def worker_customer(client):
    key = uuid4().hex
    response = client.post(
        "/api/v1/customers",
        json={
            "id": key,
            "display_name": "Worker test",
            "expected_management_account_id": "123456789012",
            "expected_home_region": "eu-west-1",
            "expected_installer_stack_name": "AWSAccelerator-InstallerStack",
        },
    )
    assert response.status_code == 201
    return key
