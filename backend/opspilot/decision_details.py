from datetime import datetime
from math import floor
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

from .database import as_utc
from .enquiries import Review
from .refunds import Decision
from .reservation_contract import ReservationSnapshot

MANUAL_REASONS = {
    "APPLICABLE_POLICY_UNAVAILABLE": "The booked policy could not be verified for this enquiry.",
    "RESERVATION_STATE_UNSUPPORTED": "The reservation details do not support an automatic decision.",
    "RETRIEVAL_UNAVAILABLE": "The policy evidence could not be retrieved.",
    "DECISION_EVIDENCE_MISSING": "The evidence retrieved did not include the required decision clause.",
    "MODEL_UNAVAILABLE": "The assessment service could not verify the policy evidence.",
    "AI_BUDGET_EXHAUSTED": "This property has reached its daily automated assessment limit.",
    "MODEL_ABSTAINED_OR_UNVERIFIED": "The assessment did not return verifiable evidence for this decision.",
}
BLOCKED_STATES = {
    "refunded": "The reservation is already marked as refunded.",
    "completed": "The stay is already marked as completed.",
    "checked_in": "The guest is already checked in.",
}
RATE_LABELS = {"flexible": "Flexible", "non_refundable": "Non-refundable"}
STATUS_LABELS = {
    "confirmed": "Confirmed", "refunded": "Refunded", "completed": "Completed", "checked_in": "Checked in",
    "provisional": "Provisional", "cancelled": "Cancelled", "no_show": "No-show",
}


class DecisionDetails(BaseModel):
    rationale: str
    rate_plan: str
    reservation_status: str
    check_in_at: datetime
    property_timezone: str
    minutes_until_check_in: int
    refund_notice_hours: int | None = None


def describe(
    reservation: ReservationSnapshot, review: Review, current_time: datetime, property_timezone: str,
) -> DecisionDetails:
    check_in = as_utc(reservation.check_in)
    remaining = floor((check_in - current_time).total_seconds() / 60)
    try:
        ZoneInfo(property_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        property_timezone = "UTC"
    notice = None
    if review.decision == Decision.UNDETERMINED:
        rationale = MANUAL_REASONS.get(review.reason, "This reservation requires manual review.")
    elif review.decision == Decision.NOT_ELIGIBLE:
        rationale = BLOCKED_STATES[reservation.status]
    elif reservation.rate_plan == "flexible":
        notice = review.notice_hours
        rationale = (
            "The reservation meets the minimum notice required by the booked policy."
            if review.decision == Decision.STANDARD_ELIGIBLE else
            "The remaining notice is shorter than the booked policy requires for a standard refund."
        )
    else:
        rationale = "The booked rate requires a supervisor to review a refund exception."
    return DecisionDetails(
        rationale=rationale, rate_plan=RATE_LABELS.get(reservation.rate_plan, "Unrecognised"),
        reservation_status=STATUS_LABELS.get(reservation.status, "Unrecognised"),
        check_in_at=check_in, property_timezone=property_timezone, minutes_until_check_in=remaining,
        refund_notice_hours=notice,
    )
