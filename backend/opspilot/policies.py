import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.orm import Session

from .database import as_utc
from .models import EMBEDDING_DIMENSIONS, Membership, Policy, PolicyChunk, PolicyVersion, Reservation, User
from .providers import Provider, ProviderFailure
from .refunds import Decision
from .reservation_contract import ReservationSnapshot
from .telemetry import span

RATE_PLANS = ("flexible", "non_refundable")
HEADING = re.compile(r"^## (.{1,150}) \[([a-z][a-z0-9-]{0,79})\][ \t]*$", re.MULTILINE)
RULE_SECTIONS = {
    Decision.STANDARD_ELIGIBLE: "standard-refund",
    Decision.EXCEPTION_REVIEW: "exception-review",
    Decision.NOT_ELIGIBLE: "ineligible-status",
}
COMMON_RULES = {
    "ineligible-status": "A reservation that is already refunded, completed or checked in is ineligible for a standard refund.",
}
RATE_RULES = {
    "flexible": {
        "standard-refund": "A confirmed flexible reservation qualifies for a standard refund at least 48 hours before check-in.",
        "exception-review": "A supervisor may review a confirmed flexible reservation less than 48 hours before check-in.",
    },
    "non_refundable": {
        "exception-review": "A supervisor may review a confirmed non-refundable reservation before check-in.",
    },
}


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    section_id: str
    heading: str
    passage: str


def sections(markdown: str, rate_plan: str) -> list[Section]:
    matches = list(HEADING.finditer(markdown))
    if not matches or len(matches) > 40:
        raise PolicyError("Supply between 1 and 40 policy sections with unique identifiers.")
    if any(line.startswith("## ") for line in markdown[:matches[0].start()].splitlines()):
        raise PolicyError("Give each policy section a valid identifier in square brackets.")
    allowed_rules = COMMON_RULES | RATE_RULES[rate_plan]
    split = []
    seen = set()
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        passage = markdown[match.end():end].strip()
        heading, section_id = match.groups()
        if section_id in seen or not passage or len(passage) > 3000:
            raise PolicyError("Each policy section needs a unique identifier and a passage of up to 3,000 characters.")
        if any(line.startswith("## ") for line in passage.splitlines()):
            raise PolicyError("Give each policy section a valid identifier in square brackets.")
        if section_id in RULE_SECTIONS.values() and allowed_rules.get(section_id) != passage:
            raise PolicyError("A decision clause must match the supported wording for this rate plan.")
        seen.add(section_id)
        split.append(Section(section_id, heading, passage))
    return split


def embeddings(provider: Provider, texts: list[str]) -> list[list[float]]:
    with span("model.embed", model=provider.embedding_model, input_count=len(texts)):
        vectors = provider.embed(texts)
    if len(vectors) != len(texts) or any(
        not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSIONS
        or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector)
        or not any(vector)
        for vector in vectors
    ):
        raise ProviderFailure("The model returned invalid embeddings.")
    return vectors


def publish(db: Session, version: PolicyVersion, policy: Policy, provider: Provider) -> None:
    if version.status != "draft":
        raise PolicyError("This policy version is already published.")
    conditions = [
        PolicyVersion.policy_id == policy.id,
        PolicyVersion.status == "published",
        or_(PolicyVersion.effective_until.is_(None), PolicyVersion.effective_until > version.effective_from),
    ]
    if version.effective_until is not None:
        conditions.append(PolicyVersion.effective_from < version.effective_until)
    if db.scalar(select(PolicyVersion.id).where(*conditions).limit(1)) is not None:
        raise PolicyError("The effective window overlaps a published version for this property and rate plan.")
    parsed = sections(version.markdown, policy.rate_plan)
    vectors = embeddings(provider, [f"{item.heading}\n{item.passage}" for item in parsed])
    db.add_all([
        PolicyChunk(version_id=version.id, section_id=item.section_id, heading=item.heading,
                    passage=item.passage, embedding=vector)
        for item, vector in zip(parsed, vectors, strict=True)
    ])
    db.flush()
    version.embedding_model = provider.embedding_model
    version.status = "published"
    db.flush()


def visible_versions(db: Session, user: User):
    membership = select(Membership.property_code).where(Membership.user_id == user.id)
    visibility = ("property", "supervisor") if user.role == "supervisor" else ("property",)
    if not user.active or user.role not in {"staff", "supervisor"}:
        visibility = ()
    return (
        select(PolicyVersion).join(Policy, Policy.id == PolicyVersion.policy_id)
        .where(PolicyVersion.status == "published", Policy.property_code.in_(membership),
               PolicyVersion.visibility.in_(visibility))
    )


def version_for_booking(db: Session, user: User, reservation: Reservation | ReservationSnapshot) -> PolicyVersion | None:
    if reservation.booked_policy_version is None:
        return None
    confirmed_at = as_utc(reservation.confirmed_at)
    applicable = db.scalars(visible_versions(db, user).where(
        Policy.property_code == reservation.property_code,
        Policy.rate_plan == reservation.rate_plan,
        PolicyVersion.effective_from <= confirmed_at,
        or_(PolicyVersion.effective_until.is_(None), PolicyVersion.effective_until > confirmed_at),
    )).all()
    if len(applicable) != 1 or applicable[0].id != reservation.booked_policy_version:
        return None
    return applicable[0]


SearchMode = Literal["text", "vector", "hybrid"]


def retrieve(
    db: Session, version: PolicyVersion, question: str, provider: Provider, mode: SearchMode = "hybrid"
) -> list[PolicyChunk]:
    scope = select(PolicyChunk).where(PolicyChunk.version_id == version.id)
    if db.get_bind().dialect.name == "sqlite":
        candidates = db.scalars(scope).all()
        terms = set(re.findall(r"\w+", question.casefold()))
        return sorted(candidates, key=lambda item: (
            -len(terms.intersection(re.findall(r"\w+", item.passage.casefold()))), item.id
        ))[:5]
    text_rows, vector_rows = [], []
    if mode in {"text", "hybrid"}:
        language = literal_column("'english'")
        document = func.to_tsvector(language, PolicyChunk.heading + " " + PolicyChunk.passage)
        query = func.plainto_tsquery(language, question)
        text_rows = db.scalars(scope.where(document.op("@@")(query)).order_by(
            func.ts_rank_cd(document, query).desc(), PolicyChunk.id
        ).limit(5)).all()
    if mode in {"vector", "hybrid"}:
        if version.embedding_model != provider.embedding_model:
            raise ProviderFailure("The available policy uses a different embedding model.")
        vector = embeddings(provider, [question])[0]
        distance = PolicyChunk.embedding.cosine_distance(vector)
        vector_rows = db.scalars(scope.order_by(distance, PolicyChunk.id).limit(5)).all()
    scores: dict[int, float] = {}
    chunks = {}
    for ranked in (text_rows, vector_rows):
        for rank, chunk in enumerate(ranked, start=1):
            scores[chunk.id] = scores.get(chunk.id, 0) + 1 / (60 + rank)
            chunks[chunk.id] = chunk
    return [chunks[chunk_id] for chunk_id in sorted(chunks, key=lambda key: (-scores[key], key))[:5]]
