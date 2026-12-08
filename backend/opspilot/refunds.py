from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import as_utc
from .models import Membership, Reservation, User
from .reservation_contract import ReservationSnapshot

DEFAULT_NOTICE_HOURS = 48


class Decision(StrEnum):
    NOT_ACCESSIBLE = "NOT_ACCESSIBLE"
    UNDETERMINED = "UNDETERMINED"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    STANDARD_ELIGIBLE = "STANDARD_ELIGIBLE"
    EXCEPTION_REVIEW = "EXCEPTION_REVIEW"


EXPLANATIONS = {
    Decision.NOT_ELIGIBLE: "This reservation is ineligible for a standard refund because of its current status.",
    Decision.STANDARD_ELIGIBLE: "The flexible rate qualifies for a standard refund.",
    Decision.EXCEPTION_REVIEW: "A supervisor can review an exception. A refund is subject to that review.",
    Decision.UNDETERMINED: "Eligibility could not be determined. Refer this enquiry for manual review.",
}


def authorised_reservation(db: Session, user: User, reference: str) -> Reservation | None:
    if not user.active or user.role not in {"staff", "supervisor"}:
        return None
    return db.scalar(
        select(Reservation)
        .join(Membership, Membership.property_code == Reservation.property_code)
        .where(Reservation.reference == reference.upper(), Membership.user_id == user.id,
               Membership.organisation_code == user.organisation_code)
    )


def decide(
    reservation: Reservation | ReservationSnapshot, current_time: datetime, notice_hours: int = DEFAULT_NOTICE_HOURS,
) -> Decision:
    if reservation.status in {"refunded", "completed", "checked_in"}:
        return Decision.NOT_ELIGIBLE
    if reservation.status != "confirmed":
        return Decision.UNDETERMINED
    if reservation.rate_plan not in {"flexible", "non_refundable"}:
        return Decision.UNDETERMINED
    time_until_check_in = as_utc(reservation.check_in) - current_time
    if time_until_check_in <= timedelta(0):
        return Decision.UNDETERMINED
    if reservation.rate_plan == "flexible" and time_until_check_in >= timedelta(hours=notice_hours):
        return Decision.STANDARD_ELIGIBLE
    return Decision.EXCEPTION_REVIEW
