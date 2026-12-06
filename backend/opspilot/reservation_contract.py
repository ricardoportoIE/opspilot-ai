from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

Reference = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9-]{1,32}$")]


class ReservationSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    reference: Reference
    property_code: str
    rate_plan: str
    status: str
    confirmed_at: AwareDatetime
    check_in: AwareDatetime
    revision: int
    booked_policy_version: int | None
    total_minor_units: int | None = None
    currency: str | None = None
    pms_source: Literal["fixture", "opera_cloud"] | None = None
    last_synced_at: AwareDatetime | None = None


class ReservationLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["FOUND", "NOT_ACCESSIBLE"]
    reservation: ReservationSnapshot | None
