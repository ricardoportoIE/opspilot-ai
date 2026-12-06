from datetime import timedelta

from conftest import FIXED_TIME
from opspilot.models import ExceptionRequest, Reservation, SupportCase
from test_approvals import decision, draft, submit
from test_cases import action, enquire, open_case

PATH = "/api/v1/operations-dashboard"


def test_dashboard_only_exposes_assigned_properties_to_supervisors(client, login):
    assert client.get(PATH, headers=login()).status_code == 403
    assert client.get(PATH, headers=login("policy.admin")).status_code == 403
    supervisor = login("supervisor.york")
    response = client.get(PATH, headers=supervisor).json()
    assert response["properties"] == [{
        "property_code": "YORK", "open_cases": 0, "overdue_cases": 0,
        "decisions": 0, "mean_decision_seconds": None,
    }]
    assert client.get(f"{PATH}?property_code=BATH", headers=supervisor).json() == client.get(
        f"{PATH}?property_code=UNKNOWN", headers=supervisor,
    ).json()
    assert client.get(f"{PATH}?property_code=BATH", headers=supervisor).status_code == 404
    assert client.get(f"{PATH}?days=8", headers=supervisor).status_code == 422


def test_dashboard_counts_the_sla_boundary_and_measures_decisions_by_period(client, db, login):
    staff, supervisor, outside = login(), login("supervisor.york"), login("staff.bath")
    db.get(Reservation, "DEMO-BATH").status = "provisional"
    db.get(Reservation, "DEMO-REFUNDED").status = "provisional"
    db.commit()
    overdue = open_case(client, staff).json()
    outside_case = open_case(client, outside, enquire(client, outside, "DEMO-BATH")).json()
    pending = open_case(client, staff, enquire(client, staff, "DEMO-REFUNDED")).json()
    for entry in (overdue, outside_case):
        db.get(SupportCase, entry["id"]).opened_at = FIXED_TIME - timedelta(hours=24)
    db.get(SupportCase, pending["id"]).opened_at = FIXED_TIME - timedelta(hours=24) + timedelta(seconds=1)
    db.commit()
    manual = open_case(client, staff, enquire(client, staff, "DEMO-UNKNOWN")).json()
    claimed = action(client, supervisor, manual, "claim").json()
    assert action(client, supervisor, claimed, "resolve", "Booking checked.").status_code == 200
    case = db.get(SupportCase, manual["id"])
    case.resolved_at = FIXED_TIME - timedelta(days=8)
    case.opened_at = case.resolved_at - timedelta(hours=2)
    request = draft(client, staff)
    assert submit(client, staff, request).status_code == 200
    assert decision(client, supervisor, request, verdict="reject").status_code == 200
    db.get(ExceptionRequest, request["id"]).created_at = FIXED_TIME - timedelta(hours=1)
    db.commit()

    recent = client.get(f"{PATH}?days=7&property_code=YORK", headers=supervisor).json()["properties"][0]
    assert recent == {
        "property_code": "YORK", "open_cases": 2, "overdue_cases": 1,
        "decisions": 1, "mean_decision_seconds": 3600,
    }
    longer = client.get(f"{PATH}?days=30", headers=supervisor).json()["properties"][0]
    assert longer == {**recent, "decisions": 2, "mean_decision_seconds": 5400}
