from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .ai_operations import reserve_enquiry
from .case_api import can_view
from .database import as_utc
from .decision_details import STATUS_LABELS
from .identity import Actor, Clock, Db, fail, inaccessible
from .models import AuditEvent, CaseReplyDraft, CaseReplyRevision, Reservation, SupportCase
from .policy_api import ModelProvider
from .providers import ProviderFailure

router = APIRouter(prefix="/api/v1/cases/{case_id}/reply-draft", tags=["Case copilot"])
REVIEW_CATEGORIES = {
    "APPLICABLE_POLICY_UNAVAILABLE": "policy_verification",
    "RESERVATION_STATE_UNSUPPORTED": "reservation_verification",
    "AI_BUDGET_EXHAUSTED": "assessment_capacity",
}


class Generate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_revision: int = Field(strict=True, ge=1)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=1)


class Edit(Revision):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def accessible_case(db: Db, actor: Actor, case_id: UUID, lock=False) -> SupportCase:
    case = db.get(SupportCase, str(case_id), with_for_update=lock, populate_existing=lock)
    if case is None or not can_view(db, actor, case):
        raise inaccessible()
    return case


def current_case(case: SupportCase, revision: int):
    if case.revision != revision:
        raise fail(409, "STALE_CASE", "The case has changed. Generate a reply for its latest revision.")


def live_reservation(db: Db, case: SupportCase, lock: bool = False) -> Reservation:
    reservation = db.get(Reservation, case.reservation_reference, populate_existing=True, with_for_update=lock)
    if reservation is None or reservation.property_code != case.property_code:
        raise inaccessible()
    return reservation


def current_draft(db: Db, case: SupportCase, revision: int) -> CaseReplyDraft:
    draft = db.get(CaseReplyDraft, case.id, with_for_update=True)
    if draft is None:
        raise inaccessible()
    current_case(case, draft.case_revision)
    if draft.reservation_revision != live_reservation(db, case, lock=True).revision:
        raise fail(409, "STALE_RESERVATION", "The reservation has changed. Generate a new reply.")
    if draft.revision != revision or draft.approved_at is not None:
        raise fail(409, "STALE_REPLY_DRAFT", "This reply has changed or already been approved.")
    return draft


def view(db: Db, actor: Actor, case: SupportCase, draft: CaseReplyDraft):
    latest = db.get(CaseReplyRevision, (case.id, draft.revision))
    stale = case.revision != draft.case_revision or live_reservation(db, case).revision != draft.reservation_revision
    return {
        "revision": draft.revision, "case_revision": draft.case_revision, "summary": draft.summary,
        "pending_facts": draft.pending_facts, "body": latest.body, "source": draft.source,
        "approved_at": draft.approved_at, "stale": stale,
        "can_approve": actor.role == "supervisor" and actor.id != draft.creator_id,
    }


def record(db: Db, request: Request, actor: Actor, now: Clock, draft: CaseReplyDraft, event: str):
    db.add(AuditEvent(actor_id=actor.id, event=event, occurred_at=now, request_id=draft.case_id,
                      revision=draft.revision, source="copilot", correlation_id=request.state.correlation_id))


@router.get("")
def read(case_id: UUID, actor: Actor, db: Db):
    case = accessible_case(db, actor, case_id)
    draft = db.get(CaseReplyDraft, case.id)
    return view(db, actor, case, draft) if draft else None


@router.post("")
def generate(case_id: UUID, payload: Generate, request: Request, actor: Actor, db: Db, current_time: Clock,
             provider: ModelProvider):
    case = accessible_case(db, actor, case_id)
    current_case(case, payload.case_revision)
    reservation_revision = live_reservation(db, case).revision
    draft = db.get(CaseReplyDraft, case.id)
    if draft and (draft.case_revision, draft.reservation_revision) == (case.revision, reservation_revision):
        return view(db, actor, case, draft)

    status = case.status
    category = REVIEW_CATEGORIES.get(case.reason, "manual_review")
    property_code = case.property_code
    source, tone = "template", "concise"
    if reserve_enquiry(db, property_code, current_time):
        try:
            tone = provider.reply_style(status, category).tone
            source = "model" if getattr(provider, "external", False) else "simulated"
        except ProviderFailure:
            pass

    case = accessible_case(db, actor, case_id, lock=True)
    current_case(case, payload.case_revision)
    reservation = live_reservation(db, case, lock=True)
    if reservation.revision != reservation_revision:
        raise fail(409, "STALE_RESERVATION", "The reservation has changed. Generate a new reply.")
    draft = db.get(CaseReplyDraft, case.id, populate_existing=True)
    if draft and (draft.case_revision, draft.reservation_revision) == (case.revision, reservation_revision):
        return view(db, actor, case, draft)
    pending = []
    if status == "WAITING_INFORMATION":
        pending.append("Confirm the information requested in the case history.")
    if category == "policy_verification" and status != "RESOLVED":
        pending.append("Verify the policy in force at booking.")
    if status == "RESOLVED":
        pending.append("Check the recorded resolution before communicating any refund outcome.")
    summary = f"Reservation {case.reservation_reference} is under manual review."
    update = "Our team is reviewing your reservation. We will share an update once the review is complete."
    if status == "RESOLVED":
        summary = f"The manual review for reservation {case.reservation_reference} is complete."
        update = "Our team has completed the review of your reservation. Please contact us if you need more information."
    label = STATUS_LABELS.get(reservation.status, "Unverified")
    summary += f" Reservation status {label}. Check-in {as_utc(reservation.check_in):%d %b %Y, %H:%M} UTC."
    greeting = "Thank you for your patience." if tone == "reassuring" else "Thank you for contacting us."
    body = f"Hello,\n\n{greeting} {update}\n\nKind regards,\nReservations team"
    if draft is None:
        draft = CaseReplyDraft(case_id=case.id, revision=0, creator_id=actor.id)
        db.add(draft)
    draft.case_revision, draft.creator_id = case.revision, actor.id
    draft.reservation_revision = reservation_revision
    draft.revision += 1
    draft.summary, draft.pending_facts, draft.source = summary, pending, source
    draft.approved_at = draft.approved_by = None
    db.flush()
    db.add(CaseReplyRevision(case_id=case.id, revision=draft.revision, author_id=actor.id, body=body))
    record(db, request, actor, current_time, draft, "CASE_REPLY_GENERATED")
    db.commit()
    return view(db, actor, case, draft)


@router.patch("")
def edit(case_id: UUID, payload: Edit, request: Request, actor: Actor, db: Db, current_time: Clock):
    case = accessible_case(db, actor, case_id, lock=True)
    draft = current_draft(db, case, payload.revision)
    draft.revision += 1
    db.add(CaseReplyRevision(case_id=case.id, revision=draft.revision, author_id=actor.id, body=payload.body))
    record(db, request, actor, current_time, draft, "CASE_REPLY_EDITED")
    db.commit()
    return view(db, actor, case, draft)


@router.post("/approve")
def approve(case_id: UUID, payload: Revision, request: Request, actor: Actor, db: Db, current_time: Clock):
    case = accessible_case(db, actor, case_id, lock=True)
    draft = current_draft(db, case, payload.revision)
    if actor.role != "supervisor" or actor.id == draft.creator_id:
        raise fail(403, "REPLY_REVIEW_REQUIRED", "Another supervisor must approve this reply.")
    draft.approved_by, draft.approved_at = actor.id, current_time
    record(db, request, actor, current_time, draft, "CASE_REPLY_APPROVED")
    db.commit()
    return view(db, actor, case, draft)
