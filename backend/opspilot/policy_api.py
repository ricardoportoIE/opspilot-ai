from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .enquiries import citation
from .identity import Actor, Clock, Db, fail, inaccessible
from .models import AuditEvent, Policy, PolicyChunk, PolicyVersion, Property, User
from .policies import PolicyError, publish, visible_versions
from .providers import Provider, ProviderFailure, get_provider

router = APIRouter(prefix="/api/v1")
ModelProvider = Annotated[Provider, Depends(get_provider)]


class PolicyContent(BaseModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    visibility: Literal["property", "supervisor"]
    effective_from: AwareDatetime
    effective_until: AwareDatetime | None = None
    markdown: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30_000)]


class PolicyDraft(PolicyContent):
    property_code: Annotated[str, StringConstraints(pattern=r"^[A-Z]{1,20}$")]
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


def summary(version: PolicyVersion, policy: Policy) -> PolicySummary:
    return PolicySummary(
        id=version.id, property_code=policy.property_code, rate_plan=policy.rate_plan,
        label=version.label, title=version.title, status=version.status, visibility=version.visibility,
        effective_from=version.effective_from, effective_until=version.effective_until,
    )


def admin_only(actor: User):
    if actor.role != "policy_admin":
        raise fail(403, "ACCESS_DENIED", "Policy administration requires an authorised account.")


def validate_window(payload: PolicyContent):
    if payload.effective_until and payload.effective_until <= payload.effective_from:
        raise fail(422, "INVALID_WINDOW", "End the effective window after its start.")


@router.get("/policy-versions", response_model=list[PolicySummary])
def list_versions(actor: Actor, db: Db):
    admin_only(actor)
    versions = db.execute(select(PolicyVersion, Policy).join(Policy).order_by(PolicyVersion.id.desc()))
    return [summary(version, policy) for version, policy in versions]


@router.post("/policy-versions", response_model=PolicySummary, status_code=201)
def create_draft(payload: PolicyDraft, actor: Actor, db: Db):
    admin_only(actor)
    validate_window(payload)
    if db.get(Property, payload.property_code) is None:
        raise fail(422, "INVALID_PROPERTY", "Select an existing property.")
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
    version = db.get(PolicyVersion, version_id)
    if version is None:
        raise inaccessible()
    policy = db.get(Policy, version.policy_id)
    return {**summary(version, policy).model_dump(), "markdown": version.markdown}


@router.patch("/policy-versions/{version_id}", response_model=PolicySummary)
def edit_version(version_id: int, payload: PolicyContent, actor: Actor, db: Db):
    admin_only(actor)
    validate_window(payload)
    version = db.scalar(select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update())
    if version is None:
        raise inaccessible()
    if version.status != "draft":
        raise fail(409, "POLICY_IMMUTABLE", "Create a new draft to correct a published policy.")
    policy = db.get(Policy, version.policy_id)
    for field, value in payload.model_dump().items():
        setattr(version, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise fail(409, "POLICY_CONFLICT", "The version label is already in use for this policy.") from None
    return summary(version, policy)


@router.post("/policy-versions/{version_id}/publish", response_model=PolicySummary)
def publish_version(version_id: int, actor: Actor, db: Db, provider: ModelProvider):
    admin_only(actor)
    version = db.scalar(select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update())
    if version is None:
        raise inaccessible()
    policy = db.scalar(select(Policy).where(Policy.id == version.policy_id).with_for_update())
    try:
        publish(db, version, policy, provider)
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
