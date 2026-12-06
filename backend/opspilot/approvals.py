from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import as_utc
from .identity import property_access
from .models import (
    ACTIVE_REQUESTS, ApprovalDecision, AuditEvent, Enquiry, ExceptionRequest, ExceptionRevision,
    ExecutionJob, Reservation, User,
)
from .policies import version_for_booking
from .refunds import Decision, decide

DRAFT_LIFETIME = timedelta(hours=48)
APPROVAL_LIFETIME = timedelta(hours=24)


def audit(
    db: Session, event: str, actor_id: int | None, current_time: datetime, correlation_id: str,
    request: ExceptionRequest | None = None, source: str = "api",
):
    db.add(AuditEvent(
        actor_id=actor_id, event=event, occurred_at=current_time, correlation_id=correlation_id, source=source,
        request_id=request.id if request else None, revision=request.revision if request else None,
    ))


def lock_request(db: Session, request_id: str) -> ExceptionRequest | None:
    return db.scalar(select(ExceptionRequest).where(ExceptionRequest.id == request_id).with_for_update())


def valid_snapshot(db: Session, actor: User, reservation: Reservation, property_code: str,
                   policy_version_id: int, reservation_revision: int, current_time: datetime) -> bool:
    if (reservation.property_code != property_code or reservation.revision != reservation_revision
            or reservation.booked_policy_version != policy_version_id):
        return False
    version = version_for_booking(db, actor, reservation)
    return (
        version is not None and version.id == policy_version_id
        and decide(reservation, current_time, version.refund_notice_hours) == Decision.EXCEPTION_REVIEW
    )


def is_expired(request: ExceptionRequest, current_time: datetime) -> bool:
    return request.status in {"DRAFT", "PENDING_APPROVAL"} and as_utc(request.expires_at) <= current_time


def create_draft(
    db: Session, actor: User, enquiry: Enquiry, reservation: Reservation, reason: str,
    current_time: datetime, correlation_id: str, proposal: dict | None = None,
) -> ExceptionRequest | None:
    active = db.scalar(select(ExceptionRequest).where(
        ExceptionRequest.reservation_reference == reservation.reference, ExceptionRequest.status.in_(ACTIVE_REQUESTS)
    ).with_for_update())
    if active:
        if not is_expired(active, current_time):
            return None
        active.status = "EXPIRED"
        audit(db, "EXPIRED", actor.id, current_time, correlation_id, active)
        db.flush()
    request = ExceptionRequest(
        id=str(uuid4()), enquiry_id=enquiry.id, reservation_reference=reservation.reference,
        property_code=reservation.property_code, requester_id=actor.id, reservation_revision=enquiry.reservation_revision,
        policy_version_id=enquiry.policy_version_id, created_at=current_time, expires_at=current_time + DRAFT_LIFETIME,
    )
    db.add(request)
    db.flush()
    db.add(ExceptionRevision(request_id=request.id, revision=request.revision, reason=reason, proposal=proposal))
    audit(db, "DRAFT_CREATED", actor.id, current_time, correlation_id, request)
    return request


def can_view(db: Session, actor: User, request: ExceptionRequest) -> bool:
    return (
        property_access(db, actor, request.property_code) and
        (actor.id == request.requester_id or actor.role == "supervisor")
    )


def record_decision(
    db: Session, request: ExceptionRequest, actor: User, decision: str, reason: str,
    current_time: datetime, correlation_id: str,
):
    approved = decision == "approve"
    request.status = "APPROVED" if approved else "REJECTED"
    db.add(ApprovalDecision(
        request_id=request.id, revision=request.revision, supervisor_id=actor.id, decision=decision, reason=reason,
        decided_at=current_time, expires_at=current_time + APPROVAL_LIFETIME if approved else None,
    ))
    db.flush()
    if approved:
        db.add(ExecutionJob(request_id=request.id, execution_key=str(uuid4()), available_at=current_time,
                            correlation_id=correlation_id))
    audit(db, request.status, actor.id, current_time, correlation_id, request)
