from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from opspilot.models import SupportCase, Ticket


def enquire(client, headers, reference="DEMO-LEGACY"):
    response = client.post("/api/v1/enquiries", headers=headers, json={
        "reservation_reference": reference, "question": "Can this booking be refunded?",
    })
    assert response.status_code == 200
    return response.json()["enquiry_id"]


def open_case(client, headers, enquiry_id=None):
    return client.post("/api/v1/cases", headers=headers, json={"enquiry_id": enquiry_id or enquire(client, headers)})


def action(client, headers, case, name, note=None):
    return client.post(f"/api/v1/cases/{case['id']}/actions", headers=headers, json={
        "revision": case["revision"], "action": name, "note": note,
    })


def test_a_repeat_enquiry_reopens_the_same_active_case(client, db, login):
    staff = login()
    before = db.scalar(select(func.count()).select_from(SupportCase))
    opened = open_case(client, staff)
    repeat = open_case(client, staff)
    assert opened.status_code == 201
    assert repeat.status_code == 200
    assert repeat.json()["id"] == opened.json()["id"]
    assert repeat.json()["reason"] == "APPLICABLE_POLICY_UNAVAILABLE"
    assert db.scalar(select(func.count()).select_from(SupportCase)) == before + 1


def test_case_permissions_apply_to_intake_queue_details_and_actions(client, login):
    staff, other_property, administrator = login(), login("staff.bath"), login("policy.admin")
    enquiry_id = enquire(client, staff)
    assert open_case(client, other_property, enquiry_id).status_code == 404
    assert open_case(client, administrator, enquiry_id).status_code == 404
    case = open_case(client, staff, enquiry_id).json()
    assert client.get("/api/v1/cases", headers=other_property).json() == []
    assert client.get("/api/v1/cases", headers=administrator).status_code == 404
    assert client.get(f"/api/v1/cases/{case['id']}", headers=other_property).status_code == 404
    assert action(client, other_property, case, "claim").status_code == 404
    assert action(client, staff, case, "claim").status_code == 409
    assert client.get(f"/api/v1/cases/{case['id']}", headers=staff).json()["status"] == "OPEN"


def test_intake_rejects_resolved_eligibility_and_untrusted_case_fields(client, login):
    staff = login()
    eligible = enquire(client, staff, "DEMO-FLEX")
    assert open_case(client, staff, eligible).json()["detail"]["code"] == "MANUAL_REVIEW_NOT_REQUIRED"
    legacy = enquire(client, staff)
    reply = client.post("/api/v1/cases", headers=staff, json={"enquiry_id": legacy, "status": "RESOLVED"})
    assert reply.status_code == 422


def test_case_resolution_requires_live_supervisor_assignment_and_current_revision(client, db, login):
    staff, supervisor = login(), login("supervisor.york")
    tickets_before = db.scalar(select(func.count()).select_from(Ticket))
    initial = open_case(client, staff).json()
    claimed = action(client, supervisor, initial, "claim").json()
    assert claimed["status"] == "IN_REVIEW" and claimed["assignee"] == "supervisor.york"
    assert action(client, supervisor, initial, "resolve", "Old decision.").json()["detail"]["code"] == "STALE_CASE"
    assert action(client, supervisor, claimed, "resolve").status_code == 422
    waiting = action(client, supervisor, claimed, "request_information", "Please check the booking record.").json()
    assert waiting["status"] == "WAITING_INFORMATION"
    provided = action(client, staff, waiting, "provide_information", "The booking record was checked.").json()
    assert provided["status"] == "IN_REVIEW"
    closed = action(client, supervisor, provided, "resolve", "No refund was authorised.").json()
    assert closed["status"] == "RESOLVED" and closed["resolved_at"] is not None
    resolution = closed["history"][-1]
    assert resolution["actor"] == "supervisor.york" and resolution["note"] == "No refund was authorised."
    assert resolution["occurred_at"] == closed["resolved_at"]
    assert action(client, supervisor, closed, "resolve", "Repeated outcome.").status_code == 409
    assert db.scalar(select(func.count()).select_from(Ticket)) == tickets_before


def test_database_enforces_one_open_case_per_reservation(client, db, login):
    original = db.get(SupportCase, open_case(client, login()).json()["id"])
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(SupportCase(
            id=str(uuid4()), enquiry_id=original.enquiry_id, reservation_reference=original.reservation_reference,
            property_code=original.property_code, requester_id=original.requester_id,
            opened_at=original.opened_at, reason=original.reason,
        ))
        db.flush()
