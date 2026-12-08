from datetime import timedelta

from conftest import FIXED_TIME
from opspilot.ai_operations import reserve_enquiry
from opspilot.api import app
from opspilot.providers import FakeProvider, ProviderFailure, get_provider
from test_enquiries import enquire


def test_daily_limit_is_property_scoped_and_leaves_a_manual_review_enquiry(client, db, login, monkeypatch):
    monkeypatch.setenv("OPSPILOT_DAILY_AI_ENQUIRY_LIMIT", "1")
    staff = login()
    assert enquire(client, staff, "DEMO-FLEX").json()["decision"] == "STANDARD_ELIGIBLE"
    fallback = enquire(client, staff, "DEMO-FLEX").json()
    assert fallback["decision"] == "UNDETERMINED"
    assert "daily automated assessment limit" in fallback["details"]["rationale"]
    assert client.post("/api/v1/cases", headers=staff, json={"enquiry_id": fallback["enquiry_id"]}).status_code == 201
    assert reserve_enquiry(db, "BATH", FIXED_TIME)
    assert not reserve_enquiry(db, "BATH", FIXED_TIME)
    assert reserve_enquiry(db, "YORK", FIXED_TIME + timedelta(days=1))
    dashboard = client.get("/api/v1/operations-dashboard", headers=login("supervisor.york")).json()
    [metrics] = dashboard["assessments"]
    assert metrics["property_code"] == "YORK"
    assert metrics["enquiries"] == 2 and metrics["manual_fallbacks"] == metrics["model_attempts"] == 1
    assert metrics["estimated_cost_usd"] == 0.0 and metrics["input_tokens"] is None


def test_model_outage_records_a_fallback_without_returning_the_provider_error(client, login):
    class OfflineProvider(FakeProvider):
        def assess(self, *args):
            raise ProviderFailure("Internal provider detail")

    app.dependency_overrides[get_provider] = OfflineProvider
    response = enquire(client, login(), "DEMO-FLEX")
    assert response.json()["decision"] == "UNDETERMINED"
    assert "Internal provider detail" not in response.text
    response = client.get("/api/v1/operations-dashboard", headers=login("supervisor.york"))
    assert response.json()["assessments"][0]["manual_fallbacks"] == 1
