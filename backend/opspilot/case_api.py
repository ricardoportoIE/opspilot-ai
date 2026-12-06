from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select

from .approvals import audit
from .database import as_utc
from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible, property_access
from .models import Enquiry, Reservation, SupportCase, SupportCaseEvent, User
from .refunds import Decision, authorised_reservation

router = APIRouter(prefix="/api/v1/cases", tags=["Manual cases"])
CaseStatus = Literal["OPEN", "IN_REVIEW", "WAITING_INFORMATION", "RESOLVED"]
Action = Literal["claim", "request_information", "provide_information", "resolve"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class OpenCaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enquiry_id: UUID


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action
    revision: int = Field(strict=True, ge=1)
    note: Note | None = None


class CaseSummary(BaseModel):
    id: str
    reference: str
    property_code: str
    status: CaseStatus
    revision: int
    reason: str
    opened_at: datetime
    resolved_at: datetime | None
    assignee: str | None


class CaseEvent(BaseModel):
    action: str
    actor: str
    occurred_at: datetime
    note: str | None


class CaseDetail(CaseSummary):
    actions: list[Action]
    history: list[CaseEvent]


def deny(db: Db, request: Request, actor: Actor, current_time: Clock):
    audit(db, "NOT_ACCESSIBLE", actor.id, current_time, request.state.correlation_id)
    db.commit()
    raise inaccessible()


def can_view(db: Db, actor: User, case: SupportCase) -> bool:
    return property_access(db, actor, case.property_code) and (
        actor.id == case.requester_id or actor.role == "supervisor"
    )


def available_actions(db: Db, actor: User, case: SupportCase) -> list[Action]:
    if case.status == "RESOLVED":
        return []
    actions: list[Action] = []
    if actor.role == "supervisor":
        assignee = db.get(User, case.assignee_id) if case.assignee_id else None
        if not assignee or not property_access(db, assignee, case.property_code, roles=("supervisor",)):
            actions.append("claim")
        elif case.assignee_id == actor.id:
            if case.status == "IN_REVIEW":
                actions.append("request_information")
            actions.append("resolve")
    if actor.id == case.requester_id and case.status == "WAITING_INFORMATION":
        actions.append("provide_information")
    return actions


def summary(case: SupportCase, assignee: str | None) -> CaseSummary:
    return CaseSummary(
        id=case.id, reference=case.reservation_reference, property_code=case.property_code,
        status=case.status, revision=case.revision, reason=case.reason, assignee=assignee,
        opened_at=as_utc(case.opened_at), resolved_at=as_utc(case.resolved_at) if case.resolved_at else None,
    )


def detail(db: Db, actor: User, case: SupportCase) -> CaseDetail:
    assignee = db.get(User, case.assignee_id) if case.assignee_id else None
    events = db.execute(select(SupportCaseEvent, User.username).join(User).where(
        SupportCaseEvent.case_id == case.id
    ).order_by(SupportCaseEvent.id)).all()
    return CaseDetail(
        **summary(case, assignee.username if assignee else None).model_dump(),
        actions=available_actions(db, actor, case),
        history=[
            CaseEvent(action=event.action, actor=username, occurred_at=as_utc(event.occurred_at), note=event.note)
            for event, username in events
        ],
    )


def record(db: Db, case: SupportCase, actor: User, when: datetime, correlation_id: str,
           action: str, note: str | None = None):
    db.add(SupportCaseEvent(case_id=case.id, actor_id=actor.id, action=action, note=note,
                            occurred_at=when, correlation_id=correlation_id))


@router.post("", response_model=CaseDetail, status_code=201)
def open_case(payload: OpenCaseInput, request: Request, response: Response, actor: Actor, db: Db, current_time: Clock):
    enquiry = db.get(Enquiry, str(payload.enquiry_id))
    if enquiry is None or enquiry.actor_id != actor.id:
        deny(db, request, actor, current_time)
    if authorised_reservation(db, actor, enquiry.reservation_reference) is None:
        deny(db, request, actor, current_time)
    if enquiry.decision != Decision.UNDETERMINED:
        raise fail(409, "MANUAL_REVIEW_NOT_REQUIRED", "This enquiry has a recorded eligibility decision.")
    reservation = db.scalar(select(Reservation).where(
        Reservation.reference == enquiry.reservation_reference
    ).with_for_update().execution_options(populate_existing=True))
    if reservation is None or not property_access(db, actor, reservation.property_code):
        deny(db, request, actor, current_time)
    if reservation.revision != enquiry.reservation_revision:
        raise fail(409, "RESERVATION_CHANGED", "Run a new enquiry for the updated reservation.")
    existing = db.scalar(select(SupportCase).where(
        SupportCase.reservation_reference == reservation.reference, SupportCase.status != "RESOLVED"
    ).with_for_update())
    if existing is not None:
        if not can_view(db, actor, existing):
            raise fail(409, "CASE_ALREADY_OPEN", "The property already has an open review for this reservation.")
        response.status_code = 200
        return detail(db, actor, existing)
    case = SupportCase(
        id=str(uuid4()), enquiry_id=enquiry.id, reservation_reference=reservation.reference,
        property_code=reservation.property_code, requester_id=actor.id,
        reason=enquiry.decision_reason or "MANUAL_REVIEW_REQUIRED", opened_at=current_time,
    )
    db.add(case)
    db.flush()
    record(db, case, actor, current_time, request.state.correlation_id, "opened")
    db.commit()
    return detail(db, actor, case)


@router.get("", response_model=list[CaseSummary])
def queue(actor: Actor, db: Db, status: CaseStatus | None = None):
    if actor.role not in {"staff", "supervisor"}:
        raise inaccessible()
    statement = select(SupportCase, User.username).outerjoin(User, SupportCase.assignee_id == User.id).where(
        SupportCase.property_code.in_(assigned_properties(db, actor))
    )
    if actor.role == "staff":
        statement = statement.where(SupportCase.requester_id == actor.id)
    if status:
        statement = statement.where(SupportCase.status == status)
    rows = db.execute(statement.order_by(SupportCase.opened_at.desc(), SupportCase.id).limit(100))
    return [summary(case, assignee) for case, assignee in rows]


@router.get("/{case_id}", response_model=CaseDetail)
def get_case(case_id: UUID, request: Request, actor: Actor, db: Db, current_time: Clock):
    case = db.get(SupportCase, str(case_id))
    if case is None or not can_view(db, actor, case):
        deny(db, request, actor, current_time)
    return detail(db, actor, case)


@router.post("/{case_id}/actions", response_model=CaseDetail)
def take_action(case_id: UUID, payload: ActionInput, request: Request, actor: Actor, db: Db, current_time: Clock):
    case = db.scalar(select(SupportCase).where(SupportCase.id == str(case_id)).with_for_update())
    if case is None or not can_view(db, actor, case):
        deny(db, request, actor, current_time)
    if case.revision != payload.revision:
        raise fail(409, "STALE_CASE", "The case has changed. Open the latest version and try again.")
    if payload.action not in available_actions(db, actor, case):
        raise fail(409, "CASE_ACTION_UNAVAILABLE", "This action is unavailable for the current case.")
    if payload.action != "claim" and payload.note is None:
        raise fail(422, "CASE_NOTE_REQUIRED", "Add a note before recording this action.")
    if payload.action == "claim":
        case.assignee_id = actor.id
        if case.status == "OPEN":
            case.status = "IN_REVIEW"
    else:
        case.status = {
            "request_information": "WAITING_INFORMATION",
            "provide_information": "IN_REVIEW",
            "resolve": "RESOLVED",
        }[payload.action]
        if case.status == "RESOLVED":
            case.resolved_at = current_time
    case.revision += 1
    record(db, case, actor, current_time, request.state.correlation_id, payload.action, payload.note)
    db.commit()
    return detail(db, actor, case)
