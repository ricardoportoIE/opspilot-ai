from datetime import timedelta

from opspilot.api import app
from opspilot.database import now
from opspilot.models import PolicyVersion, Reservation
from opspilot.policies import policy_clauses
from test_enquiries import enquire


def draft_at(starts):
    return {
        "property_code": "YORK", "rate_plan": "flexible", "label": "24-hour-successor",
        "title": "Flexible policy preview", "visibility": "property", "refund_notice_hours": 24,
        "effective_from": starts.isoformat(),
        "markdown": "\n\n".join(f"## {section} [{section}]\n\n{passage}"
                                for section, passage in policy_clauses("flexible", 24).items()),
    }


def test_simulation_authorises_admin_and_compares_inclusive_cutoffs_without_publishing(client, db, login):
    admin = login("policy.admin")
    response = client.post("/api/v1/policy-versions", json=draft_at(now() + timedelta(days=2)), headers=admin)
    assert response.status_code == 201
    version_id = response.json()["id"]
    path = f"/api/v1/policy-versions/{version_id}/simulate"
    assert client.post(path, headers=login(), json={"minutes_before_check_in": 1440}).status_code == 403
    assert client.post(path, headers=admin, json={"minutes_before_check_in": "1440"}).status_code == 422
    just_below = client.post(path, headers=admin, json={"minutes_before_check_in": 1439}).json()
    exact = client.post(path, headers=admin, json={"minutes_before_check_in": 1440}).json()
    assert just_below["draft"]["decision"] == "EXCEPTION_REVIEW"
    assert exact["draft"] == {
        "version": "24-hour-successor", "refund_notice_hours": 24,
        "decision": "STANDARD_ELIGIBLE", "evidence_supported": True,
    }
    assert exact["current"]["refund_notice_hours"] == 48
    assert exact["current"]["decision"] == "EXCEPTION_REVIEW"
    assert db.get(PolicyVersion, version_id).status == "draft"


def test_scheduled_successor_keeps_booked_rule_and_uses_new_notice_for_new_booking(client, db, login):
    admin, staff = login("policy.admin"), login()
    start = now() + timedelta(days=2)
    prior_version_id = db.get(Reservation, "DEMO-NEW").booked_policy_version
    original = enquire(client, staff, "DEMO-NEW").json()
    version = client.post("/api/v1/policy-versions", json=draft_at(start), headers=admin).json()
    path = f"/api/v1/policy-versions/{version['id']}/publish"
    assert client.post(path, headers=admin).status_code == 409
    assert client.post(f"{path}?replace_open_window=true", headers=admin).status_code == 200
    assert db.get(PolicyVersion, prior_version_id).effective_until is not None
    old_booking = enquire(client, staff, "DEMO-NEW").json()
    assert old_booking["decision"] == original["decision"]
    assert old_booking["details"]["refund_notice_hours"] == 48
    booking = db.get(Reservation, "DEMO-NEW")
    booking.confirmed_at = start
    booking.check_in = start + timedelta(hours=36)
    booking.booked_policy_version = version["id"]
    booking.revision += 1
    db.commit()
    app.dependency_overrides[now] = lambda: start
    response = enquire(client, login(), "DEMO-NEW")
    assert response.status_code == 200
    new_booking = response.json()
    assert new_booking["decision"] == "STANDARD_ELIGIBLE"
    assert new_booking["details"]["refund_notice_hours"] == 24
    assert new_booking["citations"][0]["version"] == "24-hour-successor"


def test_successor_cannot_invalidate_a_booking_already_linked_to_the_open_policy(client, db, login):
    admin = login("policy.admin")
    start = now() + timedelta(days=2)
    booking = db.get(Reservation, "DEMO-NEW")
    prior_version_id = booking.booked_policy_version
    booking.confirmed_at = start
    db.commit()
    version_id = client.post("/api/v1/policy-versions", json=draft_at(start), headers=admin).json()["id"]
    blocked = client.post(f"/api/v1/policy-versions/{version_id}/publish?replace_open_window=true", headers=admin)
    assert blocked.status_code == 409
    assert db.get(PolicyVersion, prior_version_id).effective_until is None
    assert db.get(PolicyVersion, version_id).status == "draft"
