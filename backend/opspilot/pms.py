import json
import os
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter

from .reservation_contract import Reference
from .telemetry import log_event

Source = Literal["fixture", "opera_cloud"]
Status = Literal["confirmed", "checked_in", "completed", "cancelled", "no_show", "provisional"]
HotelId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,32}$")]
ExternalId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
STATUS_MAP: dict[str, Status] = {
    "Reserved": "confirmed",
    "InHouse": "checked_in",
    "CheckedOut": "completed",
    "Cancelled": "cancelled",
    "Canceled": "cancelled",
    "NoShow": "no_show",
    "Waitlist": "provisional",
}


class PmsUnavailable(Exception):
    pass


@dataclass(frozen=True)
class PmsStay:
    arrival_date: date
    status: Status


@dataclass(frozen=True)
class Target:
    hotel_id: str
    reservation_id: str


class Hotel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hotel_id: HotelId
    references: dict[Reference, ExternalId]


class ReservationId(BaseModel):
    id: str
    type: str


class RoomStay(BaseModel):
    arrivalDate: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class OperaReservation(BaseModel):
    hotelId: str
    reservationIdList: list[ReservationId]
    reservationStatus: str
    roomStay: RoomStay


class Reservations(BaseModel):
    reservation: list[OperaReservation]


class OperaResult(BaseModel):
    reservations: Reservations


class DemoPms:
    source: Source = "fixture"

    def target(self, property_code: str, reference: str) -> Target | None:
        return Target("DEMO-YORK", "DEMO-PMS") if (property_code, reference) == ("YORK", "DEMO-PMS") else None

    def read(self, target: Target, demo_date: date) -> PmsStay:
        return PmsStay(demo_date, "confirmed")


class OperaCloud:
    source: Source = "opera_cloud"

    def __init__(self, base_url: str, app_key: str, token: str, hotels: dict[str, Hotel],
                 transport: httpx.BaseTransport | None = None):
        url = httpx.URL(base_url)
        if (url.scheme != "https" or not url.host or url.userinfo or url.path != "/"
                or url.query or url.fragment):
            raise ValueError("An HTTPS OHIP gateway origin is required.")
        if not app_key or not token or any(ord(char) < 33 or ord(char) > 126 for char in app_key + token):
            raise ValueError("OHIP application key and access token are required.")
        if not hotels or len({hotel.hotel_id.upper() for hotel in hotels.values()}) != len(hotels):
            raise ValueError("Each property requires a separate OHIP hotel.")
        self.url = url
        self.app_key = app_key
        self.token = token
        self.hotels = hotels
        self.transport = transport

    def target(self, property_code: str, reference: str) -> Target | None:
        hotel = self.hotels.get(property_code)
        reservation_id = hotel.references.get(reference) if hotel else None
        return Target(hotel.hotel_id, reservation_id) if hotel and reservation_id else None

    def read(self, target: Target, demo_date: date) -> PmsStay:
        try:
            with httpx.Client(base_url=self.url, timeout=5.0, follow_redirects=False,
                              trust_env=False, transport=self.transport) as client:
                path = f"/rsv/v1/hotels/{target.hotel_id}/reservations/{target.reservation_id}"
                with client.stream("GET", path, params={"fetchInstructions": "Reservation"}, headers={
                    "Authorization": f"Bearer {self.token}", "x-app-key": self.app_key,
                    "x-hotelid": target.hotel_id, "Accept": "application/json",
                }) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes(chunk_size=65_536):
                        body.extend(chunk)
                        if len(body) > 1_048_576:
                            raise ValueError
            result = OperaResult.model_validate_json(body).reservations.reservation
            if len(result) != 1:
                raise ValueError
            record = result[0]
            reservation_ids = [entry.id for entry in record.reservationIdList if entry.type == "Reservation"]
            if record.hotelId != target.hotel_id or reservation_ids != [target.reservation_id]:
                raise ValueError
            return PmsStay(date.fromisoformat(record.roomStay.arrivalDate), STATUS_MAP[record.reservationStatus])
        except (httpx.HTTPError, ValueError, KeyError):
            raise PmsUnavailable from None


@lru_cache
def get_pms() -> DemoPms | OperaCloud | None:
    source = os.getenv("OPSPILOT_PMS_PROVIDER", "disabled")
    if source == "fixture" and os.getenv("OPSPILOT_DEMO", "").casefold() == "true":
        return DemoPms()
    if source == "opera_cloud":
        try:
            hotels = TypeAdapter(dict[str, Hotel]).validate_python(json.loads(os.getenv("OPSPILOT_OHIP_HOTELS", "{}")))
            return OperaCloud(os.getenv("OPSPILOT_OHIP_BASE_URL", ""), os.getenv("OPSPILOT_OHIP_APP_KEY", ""),
                              os.getenv("OPSPILOT_OHIP_ACCESS_TOKEN", ""), hotels)
        except (ValueError, httpx.InvalidURL):
            log_event("pms_configuration_invalid")
    return None
