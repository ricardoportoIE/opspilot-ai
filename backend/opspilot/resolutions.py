from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .database import as_utc
from .models import Reservation

Kind = Literal["review_only", "full_refund", "partial_refund", "travel_credit", "reschedule"]
MinorAmount = Annotated[int, Field(strict=True, gt=0, le=99_999_999)]


class ResolutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind
    amount_minor: MinorAmount | None = None
    check_in_at: AwareDatetime | None = None


class ResolutionOptions(BaseModel):
    total_minor_units: int | None
    currency: str | None


def simulate(selection: ResolutionInput, reservation: Reservation, current_time: datetime) -> dict:
    proposal = {"kind": selection.kind}
    if selection.kind == "reschedule":
        if (selection.amount_minor is not None or selection.check_in_at is None
                or selection.check_in_at <= current_time or selection.check_in_at == as_utc(reservation.check_in)):
            raise ValueError("Choose a different future check-in for the reschedule.")
        return {**proposal, "check_in_at": as_utc(selection.check_in_at).isoformat(),
                "original_check_in": as_utc(reservation.check_in).isoformat()}
    if selection.check_in_at is not None:
        raise ValueError("A check-in date is only available for rescheduling.")
    if selection.kind == "review_only":
        if selection.amount_minor is not None:
            raise ValueError("A review-only proposal does not take an amount.")
        return proposal

    total = reservation.total_minor_units
    if total is None or reservation.currency is None:
        raise ValueError("The booking does not have a verified total and currency.")
    amount = selection.amount_minor
    if selection.kind == "full_refund":
        if amount is not None:
            raise ValueError("The full refund uses the verified booking total.")
        amount = total
    elif amount is None or amount > total or (selection.kind == "partial_refund" and amount == total):
        raise ValueError("Enter an amount within the verified booking total.")
    return {**proposal, "amount_minor": amount, "currency": reservation.currency, "booking_total_minor": total}


def still_current(proposal: dict | None, reservation: Reservation, current_time: datetime) -> bool:
    if proposal is None:
        return True
    try:
        kind = proposal["kind"]
        selection = ResolutionInput(
            kind=kind,
            amount_minor=proposal.get("amount_minor") if kind in {"partial_refund", "travel_credit"} else None,
            check_in_at=proposal.get("check_in_at"),
        )
        return simulate(selection, reservation, current_time) == proposal
    except (ValueError, KeyError):
        return False
