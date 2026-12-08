import os
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from opspilot.api import app
from opspilot.database import Base, get_db, now
from opspilot.demo import DEMO_PASSWORD, seed
from opspilot.mcp_client import get_reservation_reader
from opspilot.models import User
from opspilot.refunds import authorised_reservation

FIXED_TIME = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(scope="session")
def test_engine():
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, record):
            connection.isolation_level = None
            connection.execute("PRAGMA foreign_keys=ON")

        @event.listens_for(engine, "begin")
        def begin(connection):
            connection.exec_driver_sql("BEGIN")

        Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(test_engine):
    with test_engine.connect() as connection, connection.begin() as transaction:
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            seed(session, FIXED_TIME)
            yield session
        transaction.rollback()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("OPSPILOT_DEMO", "true")
    monkeypatch.setenv("OPSPILOT_PUBLIC_ORIGIN", "http://127.0.0.1:5177")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[now] = lambda: FIXED_TIME
    app.dependency_overrides[get_reservation_reader] = lambda: (
        lambda actor_id, reference: authorised_reservation(db, db.get(User, actor_id), reference)
    )
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def login(client):
    def credentials(username="staff.york"):
        response = client.post("/api/v1/sessions", json={"username": username, "password": DEMO_PASSWORD})
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['token']}"}

    return credentials
