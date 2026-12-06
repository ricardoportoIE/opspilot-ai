from datetime import timedelta

import pytest
from sqlalchemy import select

from opspilot.models import AuditEvent, Membership, Reservation, User

from conftest import FIXED_TIME


def enquire(client, headers, reference):
    return client.post("/api/v1/enquiries", headers=headers, json={
        "reservation_reference": reference, "question": "Does this reservation qualify for a refund?",
    })


@pytest.mark.parametrize(("offset", "expected"), [
    (timedelta(hours=48, seconds=1), "STANDARD_ELIGIBLE"),
    (timedelta(hours=48), "STANDARD_ELIGIBLE"),
    (timedelta(hours=48, microseconds=-1), "EXCEPTION_REVIEW"),
])
def test_48_hour_boundary(client, db, login, offset, expected):
    db.get(Reservation, "DEMO-FLEX").check_in = FIXED_TIME + offset
    db.commit()
    result = enquire(client, login(), "DEMO-FLEX").json()
    assert result["decision"] == expected
    assert result["citations"]
    assert result["details"]["refund_notice_hours"] == 48
    expected_minutes = 2879 if expected == "EXCEPTION_REVIEW" else 2880
    assert result["details"]["minutes_until_check_in"] == expected_minutes
    assert result["permitted_next_steps"] == (["create_draft"] if expected == "EXCEPTION_REVIEW" else [])


@pytest.mark.parametrize(("reference", "expected"), [
    ("DEMO-NONREF", "EXCEPTION_REVIEW"),
    ("DEMO-REFUNDED", "NOT_ELIGIBLE"),
    ("DEMO-UNKNOWN", "UNDETERMINED"),
])
def test_fixture_decision_paths(client, login, reference, expected):
    result = enquire(client, login("supervisor.york"), reference)
    assert result.json()["decision"] == expected


def test_outside_property_matches_unknown_without_audit_details(client, db, login):
    headers = login("staff.bath")
    denied = enquire(client, headers, "DEMO-FLEX")
    missing = enquire(client, headers, "DEMO-NOT-HERE")
    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()
    audit = db.scalar(select(AuditEvent).where(AuditEvent.correlation_id == denied.headers["X-Correlation-ID"]))
    assert audit.event == "NOT_ACCESSIBLE"
    assert audit.actor_id is not None


def test_policy_admin_cannot_read_reservation_even_with_membership(client, db, login):
    admin = db.scalar(select(User).where(User.username == "policy.admin"))
    db.add(Membership(user_id=admin.id, property_code="YORK"))
    db.commit()
    assert enquire(client, login("policy.admin"), "DEMO-FLEX").status_code == 404


def test_manual_review_explains_missing_evidence_without_disclosing_a_restricted_version(client, login):
    headers = login()
    legacy = enquire(client, headers, "DEMO-LEGACY").json()
    restricted = enquire(client, headers, "DEMO-RESTRICTED").json()
    for result in (legacy, restricted):
        assert result["decision"] == "UNDETERMINED"
        assert result["details"]["rationale"] == "The booked policy could not be verified for this enquiry."
        assert result["details"]["refund_notice_hours"] is None
        assert not result["citations"]
        assert result["details"]["property_timezone"] == "Europe/London"


def test_unauthenticated_or_revoked_session_cannot_read_reservation(client, db, login):
    assert enquire(client, {}, "DEMO-FLEX").status_code == 401
    headers = login()
    db.scalar(select(User).where(User.username == "staff.york")).active = False
    db.commit()
    assert enquire(client, headers, "DEMO-FLEX").status_code == 401


def test_sign_out_revokes_bearer_token(client, login):
    headers = login()
    assert client.delete("/api/v1/sessions/current", headers=headers).status_code == 204
    assert enquire(client, headers, "DEMO-FLEX").status_code == 401
