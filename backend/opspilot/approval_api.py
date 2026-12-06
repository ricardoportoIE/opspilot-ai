from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .approvals import audit, can_view, create_draft, is_expired, lock_request, record_decision, valid_snapshot
from .database import as_utc
from .enquiries import citation
from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible, property_access
from .models import ApprovalDecision, AuditEvent, Enquiry, ExceptionRequest, ExceptionRevision, PolicyChunk, PolicyVersion, Ticket
from .policies import visible_versions
from .refunds import Decision, authorised_reservation
from .resolutions import ResolutionInput, ResolutionOptions, simulate, still_current

router = APIRouter(prefix="/api/v1")
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enquiry_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    reason: Reason
    proposal: ResolutionInput | None = None


class RevisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(strict=True, ge=1)


class EditInput(RevisionInput):
    reason: Reason
    proposal: ResolutionInput | None = None


class ApprovalInput(RevisionInput):
    decision: Literal["approve", "reject"]
    reason: Reason


def view(db: Db, item: ExceptionRequest, actor: Actor, current_time: Clock, include_history: bool = True):
    revision = db.get(ExceptionRevision, (item.id, item.revision))
    status = "EXPIRED" if is_expired(item, current_time) else item.status
    result = {
        "id": item.id, "revision": item.revision, "status": status, "reference": item.reservation_reference,
        "property_code": item.property_code, "reason": revision.reason, "expires_at": as_utc(item.expires_at),
        "decision": Decision.EXCEPTION_REVIEW, "requester_id": item.requester_id, "proposal": revision.proposal,
        "can_decide": actor.role == "supervisor" and actor.id != item.requester_id and status == "PENDING_APPROVAL",
    }
    if not include_history:
        return result
    enquiry = db.get(Enquiry, item.enquiry_id)
    approval = db.get(ApprovalDecision, item.id)
    ticket = db.get(Ticket, item.id)
    version = db.scalar(visible_versions(db, actor).where(PolicyVersion.id == item.policy_version_id))
    citations = []
    if version:
        relevant = db.scalars(select(PolicyChunk).where(
            PolicyChunk.version_id == version.id, PolicyChunk.id.in_(enquiry.citation_ids)
        ).order_by(PolicyChunk.id))
        citations = [citation(version, chunk) for chunk in relevant]
    history = db.scalars(select(AuditEvent).where(AuditEvent.request_id == item.id).order_by(AuditEvent.id))
    revisions = db.scalars(select(ExceptionRevision).where(
        ExceptionRevision.request_id == item.id,
    ).order_by(ExceptionRevision.revision))
    result.update({
        "proposals": [{"revision": entry.revision, "proposal": entry.proposal} for entry in revisions],
        "reservation_revision": item.reservation_revision, "citations": citations, "outcome": item.outcome,
        "approval_reason": approval.reason if approval else None,
        "approval_expires_at": as_utc(approval.expires_at) if approval and approval.expires_at else None,
        "ticket_reference": ticket.reference if ticket else None,
        "history": [{"event": event.event, "actor_id": event.actor_id, "source": event.source,
                     "revision": event.revision, "occurred_at": as_utc(event.occurred_at),
                     "correlation_id": event.correlation_id}
                    for event in history],
    })
    if status == "DRAFT":
        reservation = authorised_reservation(db, actor, item.reservation_reference)
        if reservation is not None:
            result["resolution_options"] = ResolutionOptions(
                total_minor_units=reservation.total_minor_units, currency=reservation.currency,
            )
    return result


def build_proposal(selection, reservation, current_time):
    if selection is None:
        return None
    try:
        return simulate(selection, reservation, current_time)
    except ValueError as error:
        raise fail(422, "INVALID_RESOLUTION", str(error)) from None


def check_proposal(db: Db, item: ExceptionRequest, actor: Actor, current_time: Clock, proposal):
    reservation = authorised_reservation(db, actor, item.reservation_reference)
    if (reservation is None
            or not valid_snapshot(db, actor, reservation, item.property_code, item.policy_version_id,
                                  item.reservation_revision, current_time)
            or not still_current(proposal, reservation, current_time)):
        raise fail(409, "PROPOSAL_CHANGED", "The booking or proposed resolution changed. Start a new enquiry.")


def deny(db: Db, request: Request, actor: Actor, current_time: Clock):
    audit(db, "NOT_ACCESSIBLE", actor.id, current_time, request.state.correlation_id)
    db.commit()
    raise inaccessible()


def require_revision(item: ExceptionRequest, revision: int):
    if item.revision != revision:
        raise fail(409, "STALE_REVISION", "The request has changed. Open the latest revision and try again.")


def check_expiry(db: Db, item: ExceptionRequest, request: Request, actor: Actor, current_time: Clock):
    if is_expired(item, current_time):
        item.status = "EXPIRED"
        audit(db, "EXPIRED", actor.id, current_time, request.state.correlation_id, item)
        db.commit()
    if item.status == "EXPIRED":
        raise fail(409, "REQUEST_EXPIRED", "This request has expired. Start a new enquiry.")


@router.post("/exception-requests", status_code=201)
def create(payload: DraftInput, request: Request, actor: Actor, db: Db, current_time: Clock):
    enquiry = db.get(Enquiry, payload.enquiry_id)
    if enquiry is None or enquiry.actor_id != actor.id:
        deny(db, request, actor, current_time)
    reservation = authorised_reservation(db, actor, enquiry.reservation_reference)
    if reservation is None:
        deny(db, request, actor, current_time)
    if (enquiry.decision != Decision.EXCEPTION_REVIEW or not enquiry.citation_ids or enquiry.policy_version_id is None
            or not valid_snapshot(db, actor, reservation, reservation.property_code, enquiry.policy_version_id,
                                  enquiry.reservation_revision, current_time)):
        raise fail(409, "ENQUIRY_NOT_ACTIONABLE", "Start a new enquiry before requesting an exception review.")
    try:
        proposal = build_proposal(payload.proposal, reservation, current_time)
        item = create_draft(db, actor, enquiry, reservation, payload.reason, current_time,
                            request.state.correlation_id, proposal)
        if item is None:
            raise fail(409, "ACTIVE_REQUEST", "An active exception request already exists for this reservation.")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise fail(409, "ACTIVE_REQUEST", "An active exception request already exists for this reservation.") from None
    return view(db, item, actor, current_time)


@router.patch("/exception-requests/{request_id}")
def edit(request_id: str, payload: EditInput, request: Request, actor: Actor, db: Db, current_time: Clock):
    item = lock_request(db, request_id)
    if item is None or item.requester_id != actor.id or not can_view(db, actor, item):
        deny(db, request, actor, current_time)
    check_expiry(db, item, request, actor, current_time)
    require_revision(item, payload.revision)
    if item.status != "DRAFT":
        raise fail(409, "REQUEST_FROZEN", "Only a draft can be edited.")
    previous = db.get(ExceptionRevision, (item.id, item.revision))
    proposal = previous.proposal
    if "proposal" in payload.model_fields_set:
        reservation = authorised_reservation(db, actor, item.reservation_reference)
        if reservation is None:
            deny(db, request, actor, current_time)
        proposal = build_proposal(payload.proposal, reservation, current_time)
    item.revision += 1
    db.add(ExceptionRevision(request_id=item.id, revision=item.revision, reason=payload.reason, proposal=proposal))
    audit(db, "DRAFT_EDITED", actor.id, current_time, request.state.correlation_id, item)
    db.commit()
    return view(db, item, actor, current_time)


@router.post("/exception-requests/{request_id}/submit")
def submit(request_id: str, payload: RevisionInput, request: Request, actor: Actor, db: Db, current_time: Clock):
    item = lock_request(db, request_id)
    if item is None or item.requester_id != actor.id or not can_view(db, actor, item):
        deny(db, request, actor, current_time)
    check_expiry(db, item, request, actor, current_time)
    require_revision(item, payload.revision)
    if item.status != "DRAFT":
        raise fail(409, "REQUEST_FROZEN", "This request has already been submitted.")
    proposal = db.get(ExceptionRevision, (item.id, item.revision)).proposal
    if proposal is not None:
        check_proposal(db, item, actor, current_time, proposal)
    item.status = "PENDING_APPROVAL"
    audit(db, "SUBMITTED", actor.id, current_time, request.state.correlation_id, item)
    db.commit()
    return view(db, item, actor, current_time)


@router.post("/exception-requests/{request_id}/decision")
def decide_request(request_id: str, payload: ApprovalInput, request: Request, actor: Actor, db: Db,
                   current_time: Clock):
    item = lock_request(db, request_id)
    if item is None or not property_access(db, actor, item.property_code, roles=("supervisor",)):
        deny(db, request, actor, current_time)
    if item.requester_id == actor.id:
        audit(db, "SELF_DECISION_DENIED", actor.id, current_time, request.state.correlation_id, item)
        db.commit()
        raise fail(403, "SELF_DECISION", "Another supervisor must decide your request.")
    check_expiry(db, item, request, actor, current_time)
    require_revision(item, payload.revision)
    if item.status != "PENDING_APPROVAL":
        raise fail(409, "REQUEST_NOT_PENDING", "This request is no longer awaiting approval.")
    proposal = db.get(ExceptionRevision, (item.id, item.revision)).proposal
    if payload.decision == "approve" and proposal is not None:
        check_proposal(db, item, actor, current_time, proposal)
    record_decision(db, item, actor, payload.decision, payload.reason, current_time, request.state.correlation_id)
    db.commit()
    return view(db, item, actor, current_time)


@router.get("/exception-requests/{request_id}")
def get_request(request_id: str, request: Request, actor: Actor, db: Db, current_time: Clock):
    item = db.get(ExceptionRequest, request_id)
    if item is None or not can_view(db, actor, item):
        deny(db, request, actor, current_time)
    return view(db, item, actor, current_time)


@router.get("/exception-requests")
def own_requests(actor: Actor, db: Db, current_time: Clock):
    if actor.role not in {"staff", "supervisor"}:
        raise fail(403, "ACCESS_DENIED", "The request workspace requires an assigned operational role.")
    records = db.scalars(select(ExceptionRequest).where(
        ExceptionRequest.requester_id == actor.id, ExceptionRequest.property_code.in_(assigned_properties(db, actor)),
    ).order_by(ExceptionRequest.created_at.desc(), ExceptionRequest.id).limit(20))
    return [view(db, record, actor, current_time, include_history=False) for record in records]


@router.get("/approval-queue")
def queue(actor: Actor, db: Db, current_time: Clock, property_code: str | None = None):
    if actor.role != "supervisor":
        raise fail(403, "ACCESS_DENIED", "The approval queue requires a supervisor account.")
    properties = assigned_properties(db, actor)
    if property_code:
        properties = [code for code in properties if code == property_code]
    items = db.scalars(select(ExceptionRequest).where(
        ExceptionRequest.status == "PENDING_APPROVAL",
        ExceptionRequest.property_code.in_(properties),
        ExceptionRequest.expires_at > current_time,
    ).order_by(ExceptionRequest.created_at, ExceptionRequest.id).limit(100))
    return [view(db, item, actor, current_time, include_history=False) for item in items]
