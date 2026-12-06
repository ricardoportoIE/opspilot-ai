from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select

from .approvals import audit
from .database import as_utc
from .identity import Actor, Clock, Db, fail, inaccessible
from .models import Membership, Property, Reservation, User
from .pms import DemoPms, OperaCloud, PmsUnavailable, Source, get_pms
from .refunds import authorised_reservation
from .reservation_contract import Reference, ReservationSnapshot

router = APIRouter(prefix="/api/v1/pms", tags=["Reservation synchronisation"])
PmsReader = Annotated[DemoPms | OperaCloud | None, Depends(get_pms)]


class PmsDetails(BaseModel):
    source: Source
    last_synced_at: datetime | None
    can_refresh: bool


def describe_pms(reader: PmsReader, reservation: ReservationSnapshot, role: str) -> PmsDetails | None:
    target = reader.target(reservation.property_code, reservation.reference) if reader else None
    source = reader.source if target and reader else reservation.pms_source
    if source is None:
        return None
    last_synced_at = reservation.last_synced_at if source == reservation.pms_source else None
    return PmsDetails(source=source, last_synced_at=as_utc(last_synced_at) if last_synced_at else None,
                      can_refresh=role == "supervisor" and target is not None)


@router.post("/reservations/{reference}/refresh", response_model=PmsDetails)
def refresh_reservation(reference: Reference, request: Request, db: Db, actor: Actor, current_time: Clock,
                        reader: PmsReader):
    if actor.role != "supervisor":
        raise inaccessible()
    initial = authorised_reservation(db, actor, reference)
    if initial is None:
        raise inaccessible()
    target = reader.target(initial.property_code, initial.reference) if reader else None
    if target is None:
        raise fail(409, "PMS_NOT_CONFIGURED", "This reservation has no active PMS connection.")

    reference, property_code = initial.reference, initial.property_code
    version = (initial.revision, initial.pms_sync_sequence)
    actor_id = actor.id
    current_check_in = as_utc(initial.check_in)
    confirmed_at = as_utc(initial.confirmed_at)
    property_timezone = db.get(Property, property_code).timezone
    db.rollback()

    try:
        zone = ZoneInfo(property_timezone)
        local_check_in = current_check_in.astimezone(zone)
        demo_date = (confirmed_at + timedelta(hours=60)).astimezone(zone).date()
        stay = reader.read(target, demo_date)
        updated_check_in = current_check_in
        if stay.arrival_date != local_check_in.date():
            moved = datetime.combine(stay.arrival_date, local_check_in.time(), tzinfo=zone)
            if moved.utcoffset() != moved.replace(fold=1).utcoffset():
                raise ValueError("The new local check-in time is ambiguous or invalid.")
            if as_utc(moved) < confirmed_at:
                raise ValueError("The new check-in precedes the booking.")
            updated_check_in = as_utc(moved)
    except (PmsUnavailable, ValueError, ZoneInfoNotFoundError):
        raise fail(503, "PMS_UNAVAILABLE", "The PMS could not verify the current reservation. Try again later.") from None

    actor = db.get(User, actor_id, with_for_update=True)
    membership = db.get(Membership, (actor_id, property_code), with_for_update=True)
    if actor is None or not actor.active or actor.role != "supervisor" or membership is None:
        raise inaccessible()
    booking = db.scalar(select(Reservation).where(
        Reservation.reference == reference, Reservation.property_code == property_code,
    ).with_for_update().execution_options(populate_existing=True))
    if booking is None:
        raise inaccessible()
    if (booking.revision, booking.pms_sync_sequence) != version:
        raise fail(409, "PMS_REFRESH_CONFLICT", "The reservation changed while synchronising. Try again.")

    status = booking.status if booking.status == "refunded" else stay.status
    if (booking.status, as_utc(booking.check_in)) != (status, updated_check_in):
        booking.status = status
        booking.check_in = updated_check_in
        booking.revision += 1
    booking.last_synced_at = current_time
    booking.pms_source = reader.source
    booking.pms_sync_sequence += 1
    audit(db, "PMS_RESERVATION_REFRESHED", actor.id, current_time, request.state.correlation_id)
    db.commit()
    return PmsDetails(source=reader.source, last_synced_at=current_time, can_refresh=True)
