import os
from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


def database_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://opspilot:opspilot-local@localhost/opspilot_demo"
    )


engine = create_engine(database_url(), pool_pre_ping=True, hide_parameters=True)


def get_db() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    # SQLite's test driver drops time zone information.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
