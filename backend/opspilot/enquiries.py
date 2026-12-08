from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session

from .models import PolicyChunk, PolicyVersion, Reservation, User
from .policies import RULE_SECTIONS, SearchMode, policy_clauses, retrieve, version_for_booking
from .providers import Evidence, Provider, ProviderFailure
from .refunds import Decision, decide
from .reservation_contract import ReservationSnapshot
from .telemetry import span


class Citation(BaseModel):
    document_id: int
    version_id: int
    version: str
    section_id: str
    chunk_id: int
    title: str
    heading: str
    source_name: str | None = None
    source_location: str | None = None


def citation(version: PolicyVersion, chunk: PolicyChunk) -> Citation:
    return Citation(document_id=version.policy_id, version_id=version.id, version=version.label,
                    section_id=chunk.section_id, chunk_id=chunk.id, title=version.title, heading=chunk.heading,
                    source_name=chunk.source_name, source_location=chunk.source_location)


@dataclass(frozen=True)
class Review:
    decision: Decision
    citations: list[Citation] = field(default_factory=list)
    retrieved: list[int] = field(default_factory=list)
    cost_usd: float | None = None
    reason: str | None = None
    notice_hours: int | None = None
    evaluated_policy_id: int | None = None
    model_attempted: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None


def review(
    db: Session, actor: User, reservation: Reservation | ReservationSnapshot, question: str, current_time: datetime,
    provider: Provider, mode: SearchMode = "hybrid", *, allocate: Callable[[], bool] | None = None,
) -> Review:
    decision = decide(reservation, current_time)
    if decision == Decision.UNDETERMINED:
        return Review(decision, reason="RESERVATION_STATE_UNSUPPORTED")
    version = version_for_booking(db, actor, reservation)
    if version is None:
        return Review(Decision.UNDETERMINED, reason="APPLICABLE_POLICY_UNAVAILABLE")
    decision = decide(reservation, current_time, version.refund_notice_hours)
    rule_section = RULE_SECTIONS[decision]
    canonical = policy_clauses(reservation.rate_plan, version.refund_notice_hours)[rule_section]
    if allocate is not None and not allocate():
        return Review(Decision.UNDETERMINED, reason="AI_BUDGET_EXHAUSTED", evaluated_policy_id=version.id)
    try:
        with span("policy.retrieve", search_mode=mode) as retrieval:
            ranked = retrieve(db, version, question, provider, mode, embedding_query=canonical)
            retrieval.set_attribute("opspilot.candidate_count", len(ranked))
    except ProviderFailure:
        return Review(Decision.UNDETERMINED, reason="RETRIEVAL_UNAVAILABLE", evaluated_policy_id=version.id)
    retrieved = [item.id for item in ranked]
    required = next((item.id for item in ranked if item.section_id == rule_section and item.passage == canonical), None)
    if required is None:
        return Review(Decision.UNDETERMINED, retrieved=retrieved, reason="DECISION_EVIDENCE_MISSING",
                      evaluated_policy_id=version.id)
    wanted = next(item for item in ranked if item.id == required)
    try:
        with span("model.assess", **{"gen_ai.request.model": provider.chat_model}) as assessment_span:
            result = provider.assess("", decision, [
                Evidence(chunk_id=required, heading=rule_section, passage=canonical)
            ], required)
            if result.input_tokens is not None:
                assessment_span.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
                assessment_span.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
    except ProviderFailure:
        return Review(Decision.UNDETERMINED, retrieved=retrieved, reason="MODEL_UNAVAILABLE",
                      evaluated_policy_id=version.id, model_attempted=True)
    cited = result.answer.cited_chunk_ids
    if result.answer.abstain or cited != [required]:
        return Review(Decision.UNDETERMINED, retrieved=retrieved, cost_usd=result.cost_usd,
                      reason="MODEL_ABSTAINED_OR_UNVERIFIED", evaluated_policy_id=version.id, model_attempted=True,
                      input_tokens=result.input_tokens, output_tokens=result.output_tokens)
    return Review(
        decision, [citation(version, wanted)], retrieved, result.cost_usd,
        notice_hours=version.refund_notice_hours, evaluated_policy_id=version.id, model_attempted=True,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
    )
