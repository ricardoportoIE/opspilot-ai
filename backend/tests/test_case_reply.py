import json

from opspilot.api import app
from opspilot.models import Reservation
from opspilot.providers import FakeProvider, OpenAIProvider, ProviderFailure, get_provider
from test_cases import action, open_case


def test_case_reply_freezes_approval_and_rechecks_case_and_reservation_revisions(client, db, login):
    staff, supervisor, outside = login(), login("supervisor.york"), login("staff.bath")
    case = open_case(client, staff).json()
    path = f"/api/v1/cases/{case['id']}/reply-draft"
    assert client.post(path, headers=outside, json={"case_revision": 1}).status_code == 404
    response = client.post(path, headers=staff, json={"case_revision": 1})
    assert response.status_code == 200 and "Verify the policy" in response.json()["pending_facts"][0]
    edited = client.patch(path, headers=staff, json={"revision": 1, "body": "We will update you after the review."})
    assert edited.json()["revision"] == 2
    assert client.post(f"{path}/approve", headers=staff, json={"revision": 2}).status_code == 403
    assert client.post(f"{path}/approve", headers=supervisor, json={"revision": 1}).status_code == 409
    approval = client.post(f"{path}/approve", headers=supervisor, json={"revision": 2})
    assert approval.json()["approved_at"] and approval.json()["body"] == "We will update you after the review."
    assert client.patch(path, headers=staff, json={"revision": 2, "body": "Changed."}).status_code == 409
    assert action(client, supervisor, case, "claim").status_code == 200
    assert client.get(path, headers=staff).json()["stale"]
    assert client.post(path, headers=staff, json={"case_revision": 1}).status_code == 409
    latest = client.post(path, headers=staff, json={"case_revision": 2}).json()
    assert latest["revision"] == 3 and latest["approved_at"] is None
    booking = db.get(Reservation, case["reference"])
    booking.revision += 1
    db.commit()
    assert client.post(f"{path}/approve", headers=supervisor, json={"revision": 3}).json()["detail"]["code"] == "STALE_RESERVATION"
    assert client.get(path, headers=staff).json()["stale"]


def test_provider_failure_uses_safe_local_reply(client, login):
    class Offline(FakeProvider):
        def reply_style(self, status, reason):
            raise ProviderFailure("Internal provider detail")

    app.dependency_overrides[get_provider] = Offline
    staff = login()
    case = open_case(client, staff).json()
    response = client.post(f"/api/v1/cases/{case['id']}/reply-draft", headers=staff, json={"case_revision": 1})
    assert response.json()["source"] == "template"
    assert "Internal provider detail" not in response.text


def test_outbound_copilot_payload_uses_codes_and_keeps_case_notes_local(client, login, monkeypatch):
    provider = OpenAIProvider("test-chat")
    def reply(path, payload):
        assert path == "chat/completions"
        facts = json.loads(payload["messages"][1]["content"])
        assert facts == {"case_status": "WAITING_INFORMATION", "review_category": "policy_verification"}
        return {"choices": [{"message": {"content": '{"tone":"reassuring"}'}}]}

    monkeypatch.setattr(provider, "_post", reply)
    staff, supervisor = login(), login("supervisor.york")
    case = open_case(client, staff).json()
    claimed = action(client, supervisor, case, "claim").json()
    waiting = action(client, supervisor, claimed, "request_information", "Avery Example, avery@example.test").json()
    app.dependency_overrides[get_provider] = lambda: provider
    response = client.post(f"/api/v1/cases/{case['id']}/reply-draft", headers=staff,
                           json={"case_revision": waiting["revision"]})
    assert response.status_code == 200 and response.json()["source"] == "model"
    assert "avery@example.test" not in response.text
