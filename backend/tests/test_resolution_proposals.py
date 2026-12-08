from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from conftest import FIXED_TIME
from opspilot.execution import execute_ticket
from opspilot.models import ExceptionRequest, ExceptionRevision, Reservation, Ticket
from opspilot.worker import claim_job
from test_approvals import decision, submit
from test_enquiries import enquire


@pytest.mark.parametrize("selection", [
    {"kind": "partial_refund", "amount_minor": 24000},
    {"kind": "travel_credit", "amount_minor": 24001},
    {"kind": "partial_refund", "amount_minor": 0},
    {"kind": "partial_refund", "amount_minor": "1000"},
    {"kind": "full_refund", "amount_minor": 500},
    {"kind": "reschedule", "check_in_at": (FIXED_TIME + timedelta(days=3)).replace(tzinfo=None).isoformat()},
    {"kind": "reschedule", "check_in_at": FIXED_TIME.isoformat()},
    {"kind": "travel_credit", "amount_minor": 1000, "currency": "EUR"},
])
def test_invalid_resolutions_cannot_create_drafts(client, login, selection):
    headers = login()
    enquiry = enquire(client, headers, "DEMO-EXCEPTION").json()
    response = client.post("/api/v1/exception-requests", headers=headers, json={
        "enquiry_id": enquiry["enquiry_id"], "reason": "Review", "proposal": selection,
    })
    assert response.status_code == 422


def create(client, headers, selection):
    enquiry = enquire(client, headers, "DEMO-EXCEPTION").json()
    response = client.post("/api/v1/exception-requests", headers=headers, json={
        "enquiry_id": enquiry["enquiry_id"], "reason": "Review", "proposal": selection,
    })
    assert response.status_code == 201
    return response.json()


def test_proposals_are_frozen_by_revision_and_supervisor_cannot_replace_them(client, db, login):
    headers, supervisor = login(), login("supervisor.york")
    draft = create(client, headers, {"kind": "full_refund"})
    assert draft["proposal"]["amount_minor"] == 24000
    assert draft["proposal"]["currency"] == "GBP"
    path = f"/api/v1/exception-requests/{draft['id']}"
    edited = client.patch(path, headers=headers, json={
        "revision": 1, "reason": "Updated", "proposal": {"kind": "partial_refund", "amount_minor": 7525},
    }).json()
    assert [entry["proposal"]["amount_minor"] for entry in edited["proposals"]] == [24000, 7525]
    if db.get_bind().dialect.name == "postgresql":
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(update(ExceptionRevision).where(ExceptionRevision.request_id == draft["id"])
                       .values(proposal={"kind": "review_only"}))
    assert submit(client, headers, edited).status_code == 200
    assert client.post(f"{path}/decision", headers=supervisor, json={
        "decision": "approve", "revision": 2, "reason": "Reviewed", "proposal": {"kind": "full_refund"},
    }).status_code == 422
    assert decision(client, supervisor, edited).json()["proposal"]["amount_minor"] == 7525
    reservation = db.get(Reservation, "DEMO-EXCEPTION")
    reservation.total_minor_units = 20000
    db.commit()
    claim = claim_job(db, FIXED_TIME)
    assert execute_ticket(db, draft["id"], claim.revision, claim.execution_key,
                          lambda: FIXED_TIME).status == "NEEDS_REVIEW"
    assert db.get(ExceptionRequest, draft["id"]).outcome == "PROPOSAL_CHANGED"
    assert db.get(Ticket, draft["id"]) is None


def test_reschedule_without_a_price_and_stale_submission(client, db, login):
    reservation = db.get(Reservation, "DEMO-EXCEPTION")
    reservation.total_minor_units = None
    reservation.currency = None
    db.commit()
    headers = login()
    enquiry = enquire(client, headers, "DEMO-EXCEPTION").json()
    assert enquiry["resolution_options"]["total_minor_units"] is None
    revised_date = FIXED_TIME + timedelta(days=8)
    proposed = create(client, headers, {"kind": "reschedule", "check_in_at": revised_date.isoformat()})
    assert proposed["proposal"]["check_in_at"] == revised_date.isoformat()
    reservation.check_in += timedelta(hours=1)
    db.commit()
    assert submit(client, headers, proposed).json()["detail"]["code"] == "PROPOSAL_CHANGED"
