from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from .enquiries import citation
from .identity import Actor, Clock, Db, fail, inaccessible
from .models import AuditEvent, Policy, PolicyChunk, PolicyVersion, Property, User
from .policies import RULE_SECTIONS, PolicyError, publish, sections, visible_versions
from .providers import Provider, ProviderFailure, get_provider
from .refunds import DEFAULT_NOTICE_HOURS, Decision, decide
from .reservation_contract import ReservationSnapshot

router = APIRouter(prefix="/api/v1")
ModelProvider = Annotated[Provider, Depends(get_provider)]


class PolicyContent(BaseModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    visibility: Literal["property", "supervisor"]
    effective_from: AwareDatetime
    effective_until: AwareDatetime | None = None
    markdown: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30_000)]
    refund_notice_hours: int = Field(default=DEFAULT_NOTICE_HOURS, strict=True, ge=1, le=720)


class PolicyDraft(PolicyContent):
    property_code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{1,20}$")]
    rate_plan: Literal["flexible", "non_refundable"]


class PolicySummary(BaseModel):
    id: int
    property_code: str
    rate_plan: str
    label: str
    title: str
    status: str
    visibility: str
    effective_from: datetime
    effective_until: datetime | None
    refund_notice_hours: int


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes_before_check_in: int = Field(strict=True, ge=0, le=525_600)


class SimulationOutcome(BaseModel):
    version: str
    refund_notice_hours: int
    decision: Decision
    evidence_supported: bool


class PolicySimulation(BaseModel):
    draft: SimulationOutcome
    current: SimulationOutcome | None


def summary(version: PolicyVersion, policy: Policy) -> PolicySummary:
    return PolicySummary(
        id=version.id, property_code=policy.property_code, rate_plan=policy.rate_plan,
        label=version.label, title=version.title, status=version.status, visibility=version.visibility,
        effective_from=version.effective_from, effective_until=version.effective_until,
        refund_notice_hours=version.refund_notice_hours,
    )


def admin_only(actor: User):
    if actor.role != "policy_admin":
        raise fail(403, "ACCESS_DENIED", "Policy administration requires an authorised account.")


def managed_properties(actor: User):
    return select(Property.code).where(Property.organisation_code == actor.organisation_code)


def managed_version(db: Db, actor: User, version_id: int, lock: bool = False):
    statement = select(PolicyVersion).join(Policy).where(
        PolicyVersion.id == version_id, Policy.property_code.in_(managed_properties(actor)),
    )
    if lock:
        statement = statement.with_for_update(of=PolicyVersion)
    version = db.scalar(statement)
    if version is None:
        raise inaccessible()
    return version


def validate_window(payload: PolicyContent, rate_plan: str):
    if payload.effective_until and payload.effective_until <= payload.effective_from:
        raise fail(422, "INVALID_WINDOW", "End the effective window after its start.")
    if rate_plan != "flexible" and payload.refund_notice_hours != DEFAULT_NOTICE_HOURS:
        raise fail(422, "NOTICE_NOT_APPLICABLE", "Notice hours apply to flexible rates.")


@router.get("/policy-versions", response_model=list[PolicySummary])
def list_versions(actor: Actor, db: Db):
    admin_only(actor)
    versions = db.execute(select(PolicyVersion, Policy).join(Policy).where(
        Policy.property_code.in_(managed_properties(actor)),
    ).order_by(PolicyVersion.id.desc()))
    return [summary(version, policy) for version, policy in versions]


@router.post("/policy-versions", response_model=PolicySummary, status_code=201)
def create_draft(payload: PolicyDraft, actor: Actor, db: Db):
    admin_only(actor)
    validate_window(payload, payload.rate_plan)
    if db.scalar(managed_properties(actor).where(Property.code == payload.property_code)) is None:
        raise fail(422, "INVALID_PROPERTY", "Select a property in your organisation.")
    policy = db.scalar(select(Policy).where(
        Policy.property_code == payload.property_code, Policy.rate_plan == payload.rate_plan
    ))
    try:
        if policy is None:
            policy = Policy(property_code=payload.property_code, rate_plan=payload.rate_plan)
            db.add(policy)
            db.flush()
        version = PolicyVersion(policy_id=policy.id, **payload.model_dump(exclude={"property_code", "rate_plan"}))
        db.add(version)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise fail(409, "POLICY_CONFLICT", "The policy changed or this version label is already in use.") from None
    return summary(version, policy)


@router.get("/policy-versions/{version_id}")
def read_version(version_id: int, actor: Actor, db: Db):
    admin_only(actor)
    version = managed_version(db, actor, version_id)
    policy = db.get(Policy, version.policy_id)
    return {**summary(version, policy).model_dump(), "markdown": version.markdown}


@router.patch("/policy-versions/{version_id}", response_model=PolicySummary)
def edit_version(version_id: int, payload: PolicyContent, actor: Actor, db: Db):
    admin_only(actor)
    version = managed_version(db, actor, version_id, lock=True)
    if version.status != "draft":
        raise fail(409, "POLICY_IMMUTABLE", "Create a new draft to correct a published policy.")
    policy = db.get(Policy, version.policy_id)
    if "refund_notice_hours" not in payload.model_fields_set:
        payload.refund_notice_hours = version.refund_notice_hours
    validate_window(payload, policy.rate_plan)
    for field, value in payload.model_dump().items():
        setattr(version, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise fail(409, "POLICY_CONFLICT", "The version label is already in use for this policy.") from None
    return summary(version, policy)


def simulate_outcome(version: PolicyVersion, snapshot: ReservationSnapshot, current_time: datetime) -> SimulationOutcome:
    decision = decide(snapshot, current_time, version.refund_notice_hours)
    parsed = sections(version.markdown, snapshot.rate_plan, version.refund_notice_hours)
    return SimulationOutcome(
        version=version.label, refund_notice_hours=version.refund_notice_hours, decision=decision,
        evidence_supported=any(section.section_id == RULE_SECTIONS.get(decision) for section in parsed),
    )


@router.post("/policy-versions/{version_id}/simulate", response_model=PolicySimulation)
def simulate(version_id: int, payload: SimulationInput, actor: Actor, db: Db, current_time: Clock):
    admin_only(actor)
    version = managed_version(db, actor, version_id)
    if version.status != "draft":
        raise fail(409, "SIMULATION_REQUIRES_DRAFT", "Select a draft policy to simulate.")
    policy = db.get(Policy, version.policy_id)
    current = db.scalar(select(PolicyVersion).where(
        PolicyVersion.policy_id == policy.id, PolicyVersion.status == "published",
        PolicyVersion.effective_from <= current_time,
        or_(PolicyVersion.effective_until.is_(None), PolicyVersion.effective_until > current_time),
    ))
    snapshot = ReservationSnapshot(
        reference="SIMULATION", property_code=policy.property_code, rate_plan=policy.rate_plan,
        status="confirmed", confirmed_at=current_time,
        check_in=current_time + timedelta(minutes=payload.minutes_before_check_in),
        revision=1, booked_policy_version=None,
    )
    try:
        return PolicySimulation(
            draft=simulate_outcome(version, snapshot, current_time),
            current=simulate_outcome(current, snapshot, current_time) if current else None,
        )
    except PolicyError as error:
        raise fail(409, "POLICY_VALIDATION_FAILED", str(error)) from None


@router.post("/policy-versions/{version_id}/publish", response_model=PolicySummary)
def publish_version(
    version_id: int, actor: Actor, db: Db, provider: ModelProvider, current_time: Clock,
    replace_open_window: bool = False,
):
    admin_only(actor)
    version = managed_version(db, actor, version_id)
    policy = db.scalar(select(Policy).where(Policy.id == version.policy_id).with_for_update())
    version = db.scalar(select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update().execution_options(
        populate_existing=True
    ))
    try:
        publish(db, version, policy, provider, replace_open_window_at=current_time if replace_open_window else None)
        db.commit()
    except PolicyError as error:
        db.rollback()
        raise fail(409, "POLICY_VALIDATION_FAILED", str(error)) from None
    except IntegrityError:
        db.rollback()
        raise fail(409, "POLICY_CONFLICT", "The policy changed or its effective window overlaps.") from None
    except ProviderFailure:
        db.rollback()
        raise fail(503, "INDEXING_UNAVAILABLE", "Indexing is unavailable. The version is still a draft.") from None
    return summary(version, policy)


@router.get("/policies/{version_id}/sections/{section_id}")
def get_passage(version_id: int, section_id: str, request: Request, actor: Actor, db: Db, current_time: Clock):
    version = db.scalar(visible_versions(db, actor).where(PolicyVersion.id == version_id))
    chunk = db.scalar(select(PolicyChunk).where(
        PolicyChunk.version_id == version.id, PolicyChunk.section_id == section_id
    )) if version else None
    if chunk is None:
        db.add(AuditEvent(actor_id=actor.id, event="NOT_ACCESSIBLE", correlation_id=request.state.correlation_id,
                          occurred_at=current_time))
        db.commit()
        raise inaccessible()
    return {"citation": citation(version, chunk), "passage": chunk.passage}
