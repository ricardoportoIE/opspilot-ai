from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import Policy, PolicyVersion, Reservation
from .policies import COMMON_RULES, RATE_RULES, publish
from .providers import Provider

POLICIES = (
    ("YORK", "flexible", "2026-v1", "York flexible refund policy", "property", "superseded"),
    ("YORK", "flexible", "2026-v2", "York flexible refund policy", "property", "current"),
    ("YORK", "non_refundable", "2026-v1", "York non-refundable policy", "property", "open"),
    ("BATH", "flexible", "2026-v1", "Bath flexible refund policy", "property", "open"),
    ("YORK", "non_refundable", "restricted-v2", "York supervisor review procedure", "supervisor", "restricted"),
)
HEADINGS = {
    "standard-refund": "Standard refunds",
    "exception-review": "Supervisor review",
    "ineligible-status": "Reservation status",
}


def seed_policies(db: Session, current_time, provider: Provider):
    change_date = current_time - timedelta(hours=12)
    for property_code, rate_plan, label, title, visibility, window in POLICIES:
        policy = db.scalar(select(Policy).where(Policy.property_code == property_code, Policy.rate_plan == rate_plan))
        if policy is None:
            policy = Policy(property_code=property_code, rate_plan=rate_plan)
            db.add(policy)
            db.flush()
        if db.scalar(select(PolicyVersion.id).where(PolicyVersion.policy_id == policy.id, PolicyVersion.label == label)):
            continue
        markdown = "# Synthetic demonstration policy\n\n"
        for section_id, passage in (COMMON_RULES | RATE_RULES[rate_plan]).items():
            markdown += f"## {HEADINGS[section_id]} [{section_id}]\n\n{passage}\n\n"
        version_notes = {
            "superseded": "Record the reservation reference in the front-desk shift log.",
            "current": "Record the reservation reference in the reservation enquiry workspace.",
            "restricted": "Review this request under the supervisor queue procedure.",
            "open": "Use the reservation enquiry workspace to record your decision.",
        }
        markdown += f"## Operational guidance [guidance]\n\n{version_notes[window]}"
        version = PolicyVersion(
            policy_id=policy.id, label=label, title=title, visibility=visibility, markdown=markdown,
            effective_from=change_date if window in {"current", "restricted"} else current_time - timedelta(days=365),
            effective_until=change_date if window in {"superseded"} or (window == "open" and property_code == "YORK")
            else None,
        )
        db.add(version)
        db.flush()
        publish(db, version, policy, provider)


def link_booked_policies(db: Session, demo_references: list[str]):
    for reservation in db.scalars(select(Reservation).where(
        Reservation.reference.in_(demo_references), Reservation.booked_policy_version.is_(None),
        Reservation.reference != "DEMO-LEGACY",
    )):
        reservation.booked_policy_version = db.scalar(
            select(PolicyVersion.id).join(Policy).where(
                Policy.property_code == reservation.property_code,
                Policy.rate_plan == reservation.rate_plan,
                PolicyVersion.status == "published",
                PolicyVersion.effective_from <= reservation.confirmed_at,
                or_(PolicyVersion.effective_until.is_(None), PolicyVersion.effective_until > reservation.confirmed_at),
            )
        )
