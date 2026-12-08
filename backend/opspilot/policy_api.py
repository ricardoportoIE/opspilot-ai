import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from hashlib import sha256
from threading import BoundedSemaphore
from typing import Annotated, Literal
from urllib.parse import unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .enquiries import citation
from .identity import Actor, Clock, Db, fail, inaccessible
from .http_security import MAX_DOCUMENT_BODY
from .models import AuditEvent, Policy, PolicyChunk, PolicyDocumentImport, PolicyVersion, Property, User
from .policies import RULE_SECTIONS, PolicyError, policy_clauses, publish, sections, visible_versions
from .providers import Provider, ProviderFailure, get_provider
from .refunds import DEFAULT_NOTICE_HOURS, Decision, decide
from .reservation_contract import ReservationSnapshot

router = APIRouter(prefix="/api/v1")
ModelProvider = Annotated[Provider, Depends(get_provider)]
DOCUMENT_SLOTS = BoundedSemaphore(2)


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
    document_import_id: UUID | None = None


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
    import_id = str(payload.document_import_id) if payload.document_import_id else None
    if import_id:
        imported = db.get(PolicyDocumentImport, import_id)
        if imported is None or imported.actor_id != actor.id or imported.property_code != payload.property_code:
            raise inaccessible()
    policy = db.scalar(select(Policy).where(
        Policy.property_code == payload.property_code, Policy.rate_plan == payload.rate_plan
    ))
    try:
        if policy is None:
            policy = Policy(property_code=payload.property_code, rate_plan=payload.rate_plan)
            db.add(policy)
            db.flush()
        version = PolicyVersion(policy_id=policy.id, document_import_id=import_id,
                                **payload.model_dump(exclude={"property_code", "rate_plan", "document_import_id"}))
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


@router.post("/policy-document-imports", status_code=201)
async def import_policy_document(
    request: Request, actor: Actor, db: Db, property_code: str,
    rate_plan: Literal["flexible", "non_refundable"], notice_hours: int = DEFAULT_NOTICE_HOURS,
):
    admin_only(actor)
    if db.scalar(managed_properties(actor).where(Property.code == property_code)) is None:
        raise inaccessible()
    if notice_hours < 1 or notice_hours > 720 or rate_plan == "non_refundable" and notice_hours != DEFAULT_NOTICE_HOURS:
        raise fail(422, "INVALID_NOTICE", "Check the notice hours for the selected rate plan.")
    types = {"application/pdf": "pdf",
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx"}
    kind = types.get(request.headers.get("content-type"))
    if kind is None:
        raise fail(415, "UNSUPPORTED_DOCUMENT", "Choose a PDF or Word document.")
    name = unquote(request.headers.get("x-document-name", "policy." + kind))
    filename = re.sub(r"[^a-zA-Z0-9._ -]", "_", name).strip(" .")[:120] or "policy." + kind
    data = bytearray()
    async for piece in request.stream():
        if len(data) + len(piece) > MAX_DOCUMENT_BODY:
            raise fail(413, "DOCUMENT_TOO_LARGE", "Choose a document no larger than 2 MiB.")
        data.extend(piece)
    if not DOCUMENT_SLOTS.acquire(blocking=False):
        raise fail(429, "DOCUMENT_IMPORT_BUSY", "Document processing is busy. Try again shortly.")
    try:
        extracted = await run_in_threadpool(
            subprocess.run, [sys.executable, "-m", "opspilot.policy_documents", kind], input=data,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True,
            env={"PYTHONUTF8": "1", **{key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}},
        )
        blocks = json.loads(extracted.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise fail(422, "DOCUMENT_UNREADABLE", "Choose a readable, unencrypted document with selectable text.") from None
    finally:
        DOCUMENT_SLOTS.release()
    passages = []
    anchors = {}
    rules = policy_clauses(rate_plan, notice_hours)
    for location, text in blocks:
        for section_id, rule in rules.items():
            if rule in text and section_id not in anchors:
                passages.append((section_id, location, rule))
                anchors[section_id] = {"location": location, "sha256": sha256(rule.encode()).hexdigest()}
                text = text.replace(rule, "", 1).strip()
        if text:
            section_id = f"document-passage-{len(passages) + 1}"
            passages.append((section_id, location, text))
            anchors[section_id] = {"location": location, "sha256": sha256(text.encode()).hexdigest()}
    markdown = "\n\n".join(f"## {location} [{section_id}]\n\n{text}" for section_id, location, text in passages)
    if len(markdown) > 30_000 or len(passages) > 40:
        raise fail(422, "DOCUMENT_TOO_LONG", "Split the document into shorter policy drafts.")
    imported = PolicyDocumentImport(id=str(uuid4()), actor_id=actor.id, property_code=property_code,
                                    filename=filename, sha256=sha256(data).hexdigest(), anchors=anchors)
    db.add(imported)
    db.commit()
    return {"id": imported.id, "filename": filename, "markdown": markdown, "locations": len(passages)}


@router.get("/policy-versions/{version_id}/changes")
def compare_sections(version_id: int, actor: Actor, db: Db, current_time: Clock):
    admin_only(actor)
    draft = managed_version(db, actor, version_id)
    policy = db.get(Policy, draft.policy_id)
    current = db.scalar(select(PolicyVersion).where(
        PolicyVersion.policy_id == policy.id, PolicyVersion.status == "published",
        PolicyVersion.effective_from <= current_time,
        or_(PolicyVersion.effective_until.is_(None), PolicyVersion.effective_until > current_time),
    ))
    try:
        updated = {item.section_id: item for item in sections(draft.markdown, policy.rate_plan, draft.refund_notice_hours)}
        previous = {item.section_id: item for item in sections(current.markdown, policy.rate_plan, current.refund_notice_hours)} if current else {}
    except PolicyError as error:
        raise fail(409, "POLICY_VALIDATION_FAILED", str(error)) from None
    return {
        "current": current.label if current else None,
        "added": sorted(updated.keys() - previous.keys()),
        "removed": sorted(previous.keys() - updated.keys()),
        "edited": sorted(key for key in previous.keys() & updated.keys() if previous[key] != updated[key]),
    }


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
