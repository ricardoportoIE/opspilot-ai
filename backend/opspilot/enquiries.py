from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session

from .models import PolicyChunk, PolicyVersion, Reservation, User
from .policies import RULE_SECTIONS, SearchMode, retrieve, version_for_booking
from .providers import Evidence, Provider, ProviderFailure
from .refunds import Decision, decide
from .reservation_contract import ReservationSnapshot


class Citation(BaseModel):
    document_id: int
    version_id: int
    version: str
    section_id: str
    chunk_id: int
    title: str
    heading: str


def citation(version: PolicyVersion, chunk: PolicyChunk) -> Citation:
    return Citation(document_id=version.policy_id, version_id=version.id, version=version.label,
                    section_id=chunk.section_id, chunk_id=chunk.id, title=version.title, heading=chunk.heading)


@dataclass(frozen=True)
class Review:
    decision: Decision
    citations: list[Citation] = field(default_factory=list)
    retrieved: list[int] = field(default_factory=list)
    cost_usd: float | None = None


def review(
    db: Session, actor: User, reservation: Reservation | ReservationSnapshot, question: str, current_time: datetime,
    provider: Provider, mode: SearchMode = "hybrid",
) -> Review:
    decision = decide(reservation, current_time)
    if decision == Decision.UNDETERMINED:
        return Review(decision)
    version = version_for_booking(db, actor, reservation)
    if version is None:
        return Review(Decision.UNDETERMINED)
    try:
        ranked = retrieve(db, version, question, provider, mode)
    except ProviderFailure:
        return Review(Decision.UNDETERMINED)
    retrieved = [item.id for item in ranked]
    required = next((item.id for item in ranked if item.section_id == RULE_SECTIONS[decision]), None)
    if required is None:
        return Review(Decision.UNDETERMINED, retrieved=retrieved)
    wanted = {item.id: item for item in ranked}
    try:
        result = provider.assess(question, decision, [
            Evidence(chunk_id=item.id, heading=item.heading, passage=item.passage) for item in ranked
        ], required)
    except ProviderFailure:
        return Review(Decision.UNDETERMINED, retrieved=retrieved)
    cited = result.answer.cited_chunk_ids
    if (result.answer.abstain or required not in cited or len(cited) != len(set(cited))
            or any(item not in wanted for item in cited)):
        return Review(Decision.UNDETERMINED, retrieved=retrieved, cost_usd=result.cost_usd)
    return Review(decision, [citation(version, wanted[item]) for item in cited], retrieved, result.cost_usd)
