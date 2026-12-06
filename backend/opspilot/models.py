from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base

EMBEDDING_DIMENSIONS = 128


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
    booked_policy_version: Mapped[int | None] = mapped_column(ForeignKey("policy_versions.id"), index=True)


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (UniqueConstraint("property_code", "rate_plan", name="policy_scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), index=True)
    rate_plan: Mapped[str] = mapped_column(String(30))


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "label", name="policy_version_label"),
        CheckConstraint("status in ('draft', 'published')", name="policy_version_status"),
        CheckConstraint("visibility in ('property', 'supervisor')", name="policy_version_visibility"),
        CheckConstraint("effective_until is null or effective_until > effective_from", name="policy_version_window"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id"), index=True)
    label: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(10), default="draft")
    visibility: Mapped[str] = mapped_column(String(15))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    markdown: Mapped[str] = mapped_column(Text)
    embedding_model: Mapped[str | None] = mapped_column(String(100))


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"
    __table_args__ = (UniqueConstraint("version_id", "section_id", name="policy_version_section"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("policy_versions.id"), index=True)
    section_id: Mapped[str] = mapped_column(String(80))
    heading: Mapped[str] = mapped_column(String(150))
    passage: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS).with_variant(JSON, "sqlite"))


class Enquiry(Base):
    __tablename__ = "enquiries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reservation_reference: Mapped[str] = mapped_column(ForeignKey("reservations.reference"))
    reservation_revision: Mapped[int]
    decision: Mapped[str] = mapped_column(String(24))
    policy_version_id: Mapped[int | None] = mapped_column(ForeignKey("policy_versions.id"))
    citation_ids: Mapped[list[int]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event: Mapped[str] = mapped_column(String(40))
    correlation_id: Mapped[str] = mapped_column(String(36))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
