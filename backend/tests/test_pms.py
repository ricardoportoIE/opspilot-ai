from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from conftest import FIXED_TIME
from opspilot.api import app
from opspilot.database import as_utc, now
from opspilot.models import Membership, Reservation, User
from opspilot.pms import Hotel, OperaCloud, get_pms
from test_enquiries import enquire

PATH = "/api/v1/pms/reservations"
HOTEL = "SANDBOX1"
REFERENCE = "DEMO-PMS"
EXTERNAL_ID = "12345"
ARRIVAL = (FIXED_TIME + timedelta(days=1)).date().isoformat()


def oracle_payload(*, hotel=HOTEL, reservation=EXTERNAL_ID, status="Reserved", arrival=ARRIVAL):
    return {"reservations": {"reservation": [{
        "hotelId": hotel,
        "reservationIdList": [{"id": reservation, "type": "Reservation"},
                              {"id": "465", "type": "Confirmation"}],
        "reservationStatus": status,
        "roomStay": {"arrivalDate": arrival},
        "reservationGuests": [{"givenName": "Synthetic", "surname": "Guest"}],
    }]}}


def configure(handler, reference=REFERENCE):
    reader = OperaCloud(
        "https://sandbox.example.test", "synthetic-app-key", "synthetic-token",
        {"YORK": Hotel(hotel_id=HOTEL, references={reference: EXTERNAL_ID})}, httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_pms] = lambda: reader
    return reader


def test_refresh_is_a_scoped_get_and_preserves_the_booked_policy(client, db, login):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.method == "GET"
        assert request.url.path == f"/rsv/v1/hotels/{HOTEL}/reservations/{EXTERNAL_ID}"
        assert request.url.params == httpx.QueryParams("fetchInstructions=Reservation")
        assert request.headers["authorization"] == "Bearer synthetic-token"
        assert request.headers["x-app-key"] == "synthetic-app-key"
        assert request.headers["x-hotelid"] == HOTEL
        return httpx.Response(200, json=oracle_payload(status="InHouse"))

    configure(handler)
    original = db.get(Reservation, REFERENCE)
    policy_id, revision = original.booked_policy_version, original.revision
    staff, supervisor, outside = login(), login("supervisor.york"), login("staff.bath")
    assert client.post(f"{PATH}/{REFERENCE}/refresh", headers=staff).status_code == 404
    assert client.post(f"{PATH}/{REFERENCE}/refresh", headers=outside).status_code == 404
    assert client.post(f"{PATH}/DEMO-BATH/refresh", headers=supervisor).status_code == 404
    assert client.post(f"{PATH}/DEMO-FLEX/refresh", headers=supervisor).status_code == 409
    assert calls == []
    assert enquire(client, staff, REFERENCE).json()["pms"] == {
        "source": "opera_cloud", "last_synced_at": None, "can_refresh": False,
    }

    response = client.post(f"{PATH}/{REFERENCE}/refresh", headers=supervisor)
    assert response.status_code == 200 and len(calls) == 1
    updated = db.get(Reservation, REFERENCE)
    assert updated.revision == revision + 1 and updated.booked_policy_version == policy_id
    assert updated.status == "checked_in"
    assert as_utc(updated.check_in).date().isoformat() == ARRIVAL
    decision = enquire(client, staff, REFERENCE).json()
    assert decision["decision"] == "NOT_ELIGIBLE"
    assert decision["pms"]["last_synced_at"] == response.json()["last_synced_at"]
    assert "Guest" not in str(decision)

    app.dependency_overrides[now] = lambda: FIXED_TIME + timedelta(minutes=3)
    repeated = client.post(f"{PATH}/{REFERENCE}/refresh", headers=supervisor)
    assert repeated.status_code == 200 and len(calls) == 2
    assert repeated.json()["last_synced_at"] != response.json()["last_synced_at"]
    assert db.get(Reservation, REFERENCE).revision == revision + 1


@pytest.mark.parametrize("failure", ["hotel", "identity", "status", "date", "redirect", "timeout", "oversize"])
def test_mismatched_or_failed_provider_response_preserves_the_cached_snapshot(client, db, login, failure):
    booking = db.get(Reservation, REFERENCE)
    booking.pms_source = "opera_cloud"
    booking.last_synced_at = FIXED_TIME - timedelta(hours=1)
    booking.pms_sync_sequence = 1
    db.commit()
    previous = (booking.status, booking.check_in, booking.revision, booking.last_synced_at)

    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("The upstream response contains synthetic confidential data.", request=request)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://secondary.example.test"})
        if failure == "oversize":
            return httpx.Response(200, content=b" " * 1_048_577)
        replacements = {
            "hotel": {"hotel": "OTHER"}, "identity": {"reservation": "12346"},
            "status": {"status": "Unrecognised"}, "date": {"arrival": "2026-03-99"},
        }
        return httpx.Response(200, json=oracle_payload(**replacements[failure]))

    configure(handler)
    response = client.post(f"{PATH}/{REFERENCE}/refresh", headers=login("supervisor.york"))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PMS_UNAVAILABLE"
    assert "confidential" not in response.text
    current = db.get(Reservation, REFERENCE)
    assert (current.status, current.check_in, current.revision, current.last_synced_at) == previous


def test_concurrent_refresh_cannot_overwrite_a_newer_snapshot(client, db, login):
    def handler(request):
        booking = db.get(Reservation, REFERENCE)
        booking.pms_sync_sequence += 1
        booking.last_synced_at = FIXED_TIME
        booking.pms_source = "opera_cloud"
        db.commit()
        return httpx.Response(200, json=oracle_payload(status="InHouse"))

    configure(handler)
    supervisor = login("supervisor.york")
    response = client.post(f"{PATH}/{REFERENCE}/refresh", headers=supervisor)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "PMS_REFRESH_CONFLICT"
    assert db.get(Reservation, REFERENCE).status == "confirmed"


def test_pms_cannot_reopen_a_refunded_booking(client, db, login):
    configure(lambda request: httpx.Response(200, json=oracle_payload()), reference="DEMO-REFUNDED")
    supervisor = login("supervisor.york")
    assert client.post(f"{PATH}/DEMO-REFUNDED/refresh", headers=supervisor).status_code == 200
    assert db.get(Reservation, "DEMO-REFUNDED").status == "refunded"


def test_refresh_rechecks_membership_after_the_provider_read(client, db, login):
    def handler(request):
        supervisor = db.scalar(select(User).where(User.username == "supervisor.york"))
        db.delete(db.get(Membership, (supervisor.id, "YORK")))
        db.commit()
        return httpx.Response(200, json=oracle_payload(status="InHouse"))

    configure(handler)
    response = client.post(f"{PATH}/{REFERENCE}/refresh", headers=login("supervisor.york"))
    assert response.status_code == 404
    assert db.get(Reservation, REFERENCE).last_synced_at is None


@pytest.mark.parametrize("url", ["http://sandbox.example.test", "https://sandbox.example.test/some/path"])
def test_ohip_configuration_requires_an_https_origin(url):
    with pytest.raises(ValueError):
        OperaCloud(url, "synthetic-app-key", "synthetic-token", {
            "YORK": Hotel(hotel_id=HOTEL, references={REFERENCE: EXTERNAL_ID}),
        })
