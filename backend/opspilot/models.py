from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Property(Base):
    __tablename__ = "properties"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(50), default="Europe/London")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role in ('staff', 'supervisor', 'policy_admin')", name="user_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(150))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(default=True)


class Membership(Base):
    __tablename__ = "property_memberships"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), primary_key=True)


class LoginSession(Base):
    __tablename__ = "sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Reservation(Base):
    __tablename__ = "reservations"

    reference: Mapped[str] = mapped_column(String(32), primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), index=True)
    rate_plan: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(24))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    check_in: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(default=1)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event: Mapped[str] = mapped_column(String(40))
    correlation_id: Mapped[str] = mapped_column(String(36))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
