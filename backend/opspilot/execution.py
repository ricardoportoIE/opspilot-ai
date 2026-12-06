from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from .approvals import audit, lock_request, valid_snapshot
from .database import as_utc
from .models import ApprovalDecision, ExceptionRequest, ExceptionRevision, ExecutionJob, Membership, Reservation, Ticket, User
from .resolutions import still_current

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]
Revision = Annotated[int, Field(strict=True, ge=1)]


class TicketResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["CREATED", "REPLAY", "NEEDS_REVIEW", "NOT_ACCESSIBLE"]
    ticket_reference: str | None = None


def existing_ticket(db: Session, request_id: str, execution_key: str) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.request_id == request_id, Ticket.execution_key == execution_key))


def live_conditions(
    db: Session, item: ExceptionRequest, approval: ApprovalDecision, clock: Callable[[], datetime],
) -> tuple[str | None, datetime]:
    ids = {item.requester_id, approval.supervisor_id}
    actors = {user.id: user for user in db.scalars(
        select(User).where(User.id.in_(ids)).order_by(User.id).with_for_update()
    )}
    members = set(db.scalars(select(Membership.user_id).where(
        Membership.user_id.in_(ids), Membership.property_code == item.property_code,
    ).order_by(Membership.user_id).with_for_update()))
    requester, supervisor = actors.get(item.requester_id), actors.get(approval.supervisor_id)
    if (len(ids) != 2 or members != ids or requester is None or supervisor is None or not requester.active
            or not supervisor.active or requester.role not in {"staff", "supervisor"} or supervisor.role != "supervisor"):
        return "AUTHORISATION_CHANGED", clock()
    reservation = db.scalar(select(Reservation).where(
        Reservation.reference == item.reservation_reference
    ).with_for_update())
    current_time = clock()
    if approval.expires_at is None or as_utc(approval.expires_at) <= current_time:
        return "APPROVAL_EXPIRED", current_time
    if reservation is None or not valid_snapshot(db, requester, reservation, item.property_code, item.policy_version_id,
                                                 item.reservation_revision, current_time):
        return "RESERVATION_OR_POLICY_CHANGED", current_time
    revision = db.get(ExceptionRevision, (item.id, approval.revision))
    if revision is None or not still_current(revision.proposal, reservation, current_time):
        return "PROPOSAL_CHANGED", current_time
    return None, current_time


def execute_ticket(
    db: Session, request_id: str, revision: int, execution_key: str, clock: Callable[[], datetime],
) -> TicketResult:
    item = lock_request(db, request_id)
    approval = db.get(ApprovalDecision, request_id)
    job = db.get(ExecutionJob, request_id)
    if (item is None or approval is None or job is None or job.execution_key != execution_key
            or approval.decision != "approve" or item.revision != revision or approval.revision != revision):
        return TicketResult(status="NOT_ACCESSIBLE")
    ticket = existing_ticket(db, request_id, execution_key)
    if ticket:
        audit(db, "EXECUTION_REPLAY", approval.supervisor_id, clock(), job.correlation_id, item, "executor")
        db.commit()
        return TicketResult(status="REPLAY", ticket_reference=ticket.reference)
    if item.status == "NEEDS_REVIEW":
        return TicketResult(status="NEEDS_REVIEW")
    if item.status != "EXECUTING" or job.state != "CLAIMED" or job.claimed_until is None:
        return TicketResult(status="NOT_ACCESSIBLE")
    reason, current_time = live_conditions(db, item, approval, clock)
    if as_utc(job.claimed_until) <= current_time:
        return TicketResult(status="NOT_ACCESSIBLE")
    if reason:
        item.status = "NEEDS_REVIEW"
        item.outcome = reason
        audit(db, reason, approval.supervisor_id, current_time, job.correlation_id, item, "executor")
        db.commit()
        return TicketResult(status="NEEDS_REVIEW")
    reference = "TKT-" + uuid4().hex[:24].upper()
    db.add(Ticket(request_id=item.id, execution_key=execution_key, reference=reference,
                  revision=revision, created_at=current_time))
    item.status = "TICKET_CREATED"
    audit(db, "TICKET_CREATED", approval.supervisor_id, current_time, job.correlation_id, item, "executor")
    db.commit()
    return TicketResult(status="CREATED", ticket_reference=reference)
