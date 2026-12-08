from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base

EMBEDDING_DIMENSIONS = 128
DEMO_ORGANISATION = "DEMO"


class Organisation(Base):
    __tablename__ = "organisations"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Property(Base):
    __tablename__ = "properties"
    __table_args__ = (UniqueConstraint("code", "organisation_code", name="uq_properties_organisation"),)

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(50), default="Europe/London")
    organisation_code: Mapped[str] = mapped_column(
        ForeignKey("organisations.code", name="fk_properties_organisation"), server_default=DEMO_ORGANISATION,
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role in ('staff', 'supervisor', 'policy_admin')", name="user_role"),
        UniqueConstraint("id", "organisation_code", name="uq_users_organisation"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(150))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(default=True)
    organisation_code: Mapped[str] = mapped_column(
        ForeignKey("organisations.code", name="fk_users_organisation"), server_default=DEMO_ORGANISATION,
    )


class Membership(Base):
    __tablename__ = "property_memberships"
    __table_args__ = (
        ForeignKeyConstraint(["user_id", "organisation_code"], ["users.id", "users.organisation_code"],
                             name="fk_membership_user_organisation"),
        ForeignKeyConstraint(["property_code", "organisation_code"], ["properties.code", "properties.organisation_code"],
                             name="fk_membership_property_organisation"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), primary_key=True)
    organisation_code: Mapped[str] = mapped_column(String(20), server_default=DEMO_ORGANISATION)


class OIDCIdentity(Base):
    __tablename__ = "oidc_identities"

    issuer: Mapped[str] = mapped_column(String(255), primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)


class OIDCAttempt(Base):
    __tablename__ = "oidc_attempts"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    browser_hash: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[str] = mapped_column(String(100))
    verifier: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OIDCExchange(Base):
    __tablename__ = "oidc_exchanges"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SignInRateLimit(Base):
    __tablename__ = "sign_in_rate_limits"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(index=True)
    attempts: Mapped[int]


class LoginSession(Base):
    __tablename__ = "sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (CheckConstraint(
        "(total_minor_units IS NULL AND currency IS NULL) OR "
        "(total_minor_units IS NOT NULL AND currency IS NOT NULL AND total_minor_units BETWEEN 1 AND 99999999 "
        "AND length(currency) = 3 AND substr(currency, 1, 1) BETWEEN 'A' AND 'Z' "
        "AND substr(currency, 2, 1) BETWEEN 'A' AND 'Z' AND substr(currency, 3, 1) BETWEEN 'A' AND 'Z')",
        name="valid_reservation_total",
    ), CheckConstraint(
        "(pms_source IS NULL AND last_synced_at IS NULL AND pms_sync_sequence = 0) OR "
        "(pms_source IS NOT NULL AND pms_source IN ('fixture', 'opera_cloud') AND last_synced_at IS NOT NULL "
        "AND pms_sync_sequence > 0)",
        name="valid_pms_sync_state",
    ),)

    reference: Mapped[str] = mapped_column(String(32), primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), index=True)
    rate_plan: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(24))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    check_in: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(default=1)
    booked_policy_version: Mapped[int | None] = mapped_column(ForeignKey("policy_versions.id"), index=True)
    total_minor_units: Mapped[int | None]
    currency: Mapped[str | None] = mapped_column(String(3))
    pms_source: Mapped[str | None] = mapped_column(String(20))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pms_sync_sequence: Mapped[int] = mapped_column(default=0, server_default=text("0"))


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (UniqueConstraint("property_code", "rate_plan", name="policy_scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), index=True)
    rate_plan: Mapped[str] = mapped_column(String(30))


class PolicyDocumentImport(Base):
    __tablename__ = "policy_document_imports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"))
    filename: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    anchors: Mapped[dict] = mapped_column(JSON)


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "label", name="policy_version_label"),
        CheckConstraint("status in ('draft', 'published')", name="policy_version_status"),
        CheckConstraint("visibility in ('property', 'supervisor')", name="policy_version_visibility"),
        CheckConstraint("effective_until is null or effective_until > effective_from", name="policy_version_window"),
        CheckConstraint("refund_notice_hours BETWEEN 1 AND 720", name="policy_notice_window"),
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
    refund_notice_hours: Mapped[int] = mapped_column(server_default=text("48"))
    document_import_id: Mapped[str | None] = mapped_column(
        ForeignKey("policy_document_imports.id", name="fk_policy_version_import"),
    )


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"
    __table_args__ = (
        UniqueConstraint("version_id", "section_id", name="policy_version_section"),
        Index(
            "ix_policy_chunks_fts",
            text("to_tsvector('english'::regconfig, (heading::text || ' '::text) || passage)"),
            postgresql_using="gin",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("policy_versions.id"), index=True)
    section_id: Mapped[str] = mapped_column(String(80))
    heading: Mapped[str] = mapped_column(String(150))
    passage: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(String(120))
    source_location: Mapped[str | None] = mapped_column(String(40))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS).with_variant(JSON, "sqlite"))


class Enquiry(Base):
    __tablename__ = "enquiries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reservation_reference: Mapped[str] = mapped_column(ForeignKey("reservations.reference"))
    reservation_revision: Mapped[int]
    decision: Mapped[str] = mapped_column(String(24))
    decision_reason: Mapped[str | None] = mapped_column(String(64))
    policy_version_id: Mapped[int | None] = mapped_column(ForeignKey("policy_versions.id"))
    citation_ids: Mapped[list[int]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AssessmentAudit(Base):
    __tablename__ = "assessment_audits"

    enquiry_id: Mapped[str] = mapped_column(ForeignKey("enquiries.id"), primary_key=True)
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), index=True)
    policy_version_id: Mapped[int | None] = mapped_column(ForeignKey("policy_versions.id"))
    chat_model: Mapped[str] = mapped_column(String(100))
    embedding_model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(80))
    model_attempted: Mapped[bool]
    retrieved_ids: Mapped[list[int]] = mapped_column(JSON)
    correlation_id: Mapped[str] = mapped_column(String(36))
    duration_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_cost_usd: Mapped[float | None]


class AIEnquiryBudget(Base):
    __tablename__ = "ai_enquiry_budgets"
    __table_args__ = (CheckConstraint("enquiries > 0", name="ai_enquiry_budget_positive"),)

    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"), primary_key=True)
    utc_day: Mapped[date] = mapped_column(primary_key=True)
    enquiries: Mapped[int]


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_request", "request_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event: Mapped[str] = mapped_column(String(40))
    correlation_id: Mapped[str] = mapped_column(String(36))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    request_id: Mapped[str | None] = mapped_column(String(36))
    revision: Mapped[int | None]
    source: Mapped[str | None] = mapped_column(String(20))


ACTIVE_REQUESTS = ("DRAFT", "PENDING_APPROVAL", "APPROVED", "EXECUTING")
ACTIVE_CONDITION = text("status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'EXECUTING')")


class ExceptionRequest(Base):
    __tablename__ = "exception_requests"
    __table_args__ = (
        Index("uq_active_exception_reservation", "reservation_reference", unique=True,
              postgresql_where=ACTIVE_CONDITION, sqlite_where=ACTIVE_CONDITION),
        Index("ix_exception_queue", "property_code", "status", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("enquiries.id"))
    reservation_reference: Mapped[str] = mapped_column(ForeignKey("reservations.reference"))
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"))
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    policy_version_id: Mapped[int] = mapped_column(ForeignKey("policy_versions.id"))
    reservation_revision: Mapped[int]
    revision: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(24), default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(40))


class ExceptionRevision(Base):
    __tablename__ = "exception_revisions"

    request_id: Mapped[str] = mapped_column(ForeignKey("exception_requests.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    reason: Mapped[str] = mapped_column(String(1000))
    proposal: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"
    __table_args__ = (ForeignKeyConstraint(
        ["request_id", "revision"], ["exception_revisions.request_id", "exception_revisions.revision"]
    ),)

    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    revision: Mapped[int]
    supervisor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str] = mapped_column(String(1000))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExecutionJob(Base):
    __tablename__ = "execution_jobs"
    __table_args__ = (Index("ix_job_due", "state", "available_at", "claimed_until"),)

    request_id: Mapped[str] = mapped_column(ForeignKey("approval_decisions.request_id"), primary_key=True)
    execution_key: Mapped[str] = mapped_column(String(36), unique=True)
    correlation_id: Mapped[str] = mapped_column(String(36))
    state: Mapped[str] = mapped_column(String(12), default="QUEUED")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_token: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (ForeignKeyConstraint(
        ["request_id", "revision"], ["exception_revisions.request_id", "exception_revisions.revision"]
    ),)

    request_id: Mapped[str] = mapped_column(ForeignKey("approval_decisions.request_id"), primary_key=True)
    execution_key: Mapped[str] = mapped_column(ForeignKey("execution_jobs.execution_key"), unique=True)
    reference: Mapped[str] = mapped_column(String(32), unique=True)
    revision: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


OPEN_CASE_CONDITION = text("status <> 'RESOLVED'")


class SupportCase(Base):
    __tablename__ = "support_cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'IN_REVIEW', 'WAITING_INFORMATION', 'RESOLVED')", name="support_case_status",
        ),
        CheckConstraint("(status = 'OPEN') = (assignee_id IS NULL)", name="support_case_assignment"),
        CheckConstraint("(status = 'RESOLVED') = (resolved_at IS NOT NULL)", name="support_case_resolution"),
        Index("uq_open_case_reservation", "reservation_reference", unique=True,
              postgresql_where=OPEN_CASE_CONDITION, sqlite_where=OPEN_CASE_CONDITION),
        Index("ix_support_case_queue", "property_code", "status", "opened_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("enquiries.id"))
    reservation_reference: Mapped[str] = mapped_column(ForeignKey("reservations.reference"))
    property_code: Mapped[str] = mapped_column(ForeignKey("properties.code"))
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(24), default="OPEN")
    revision: Mapped[int] = mapped_column(default=1)
    reason: Mapped[str] = mapped_column(String(64))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CaseReplyDraft(Base):
    __tablename__ = "case_reply_drafts"

    case_id: Mapped[str] = mapped_column(ForeignKey("support_cases.id"), primary_key=True)
    case_revision: Mapped[int]
    reservation_revision: Mapped[int]
    revision: Mapped[int]
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str] = mapped_column(String(400))
    pending_facts: Mapped[list[str]] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(16))


class CaseReplyRevision(Base):
    __tablename__ = "case_reply_revisions"

    case_id: Mapped[str] = mapped_column(ForeignKey("case_reply_drafts.case_id"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)


class SupportCaseEvent(Base):
    __tablename__ = "support_case_events"
    __table_args__ = (Index("ix_support_case_history", "case_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("support_cases.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(24))
    note: Mapped[str | None] = mapped_column(String(1000))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    correlation_id: Mapped[str] = mapped_column(String(36))
