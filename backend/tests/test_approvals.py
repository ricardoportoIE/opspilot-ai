import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from conftest import FIXED_TIME
from opspilot.api import app
from opspilot.approvals import create_draft, record_decision
from opspilot.database import now
from opspilot.demo import seed
from opspilot.execution import TicketResult, execute_ticket
from opspilot.mcp_client import call_local_tool, executor_process
from opspilot.models import (
    ApprovalDecision, AuditEvent, Enquiry, ExceptionRequest, ExceptionRevision, ExecutionJob, PolicyChunk,
    Reservation, Ticket, User,
)
from opspilot.worker import CLAIM_LIFETIME, claim_job, finish_job
from test_enquiries import enquire


def draft(client, headers, reference="DEMO-EXCEPTION"):
    enquiry = enquire(client, headers, reference).json()
    result = client.post("/api/v1/exception-requests", headers=headers, json={
        "enquiry_id": enquiry["enquiry_id"], "reason": "The colleague requested a supervisor review.",
    })
    assert result.status_code == 201, result.json()
    return result.json()


def decision(client, headers, request, verdict="approve", revision=None):
    return client.post(f"/api/v1/exception-requests/{request['id']}/decision", headers=headers, json={
        "decision": verdict, "revision": request["revision"] if revision is None else revision,
        "reason": "I reviewed the booked policy and frozen revision.",
    })


def submit(client, headers, request):
    return client.post(f"/api/v1/exception-requests/{request['id']}/submit", headers=headers,
                       json={"revision": request["revision"]})


def approved(client, login):
    staff = login()
    item = draft(client, staff)
    assert submit(client, staff, item).status_code == 200
    response = decision(client, login("supervisor.york"), item)
    assert response.status_code == 200, response.json()
    return item


def test_frozen_revision_and_supervisor_property_scope(client, db, login):
    staff = login()
    item = draft(client, staff)
    path = f"/api/v1/exception-requests/{item['id']}"
    assert client.get(path, headers=login("staff.bath")).status_code == 404
    own = client.get("/api/v1/exception-requests", headers=staff).json()
    assert item["id"] in {record["id"] for record in own}
    assert client.get("/api/v1/exception-requests", headers=login("staff.bath")).json() == []
    assert client.patch(path, headers=staff, json={"revision": 1, "reason": "Updated operational reason."}).status_code == 200
    duplicate = client.post("/api/v1/exception-requests", headers=staff, json={
        "enquiry_id": db.get(ExceptionRequest, item["id"]).enquiry_id, "reason": "Second attempt.",
    })
    assert duplicate.json()["detail"]["code"] == "ACTIVE_REQUEST"
    assert submit(client, staff, item).json()["detail"]["code"] == "STALE_REVISION"
    assert submit(client, staff, dict(item, revision=2)).json()["status"] == "PENDING_APPROVAL"
    assert client.patch(path, headers=staff, json={"revision": 2, "reason": "After submission"}).status_code == 409
    assert decision(client, staff, item, revision=2).status_code == 404
    supervisor = login("supervisor.york")
    assert client.get("/api/v1/approval-queue?property_code=BATH", headers=supervisor).json() == []
    assert decision(client, supervisor, item).json()["detail"]["code"] == "STALE_REVISION"
    assert decision(client, supervisor, item, verdict="reject", revision=2).json()["status"] == "REJECTED"
    assert db.get(ExecutionJob, item["id"]) is None


def test_supervisor_cannot_approve_own_request(client, db, login):
    supervisor = login("supervisor.york")
    item = draft(client, supervisor)
    assert submit(client, supervisor, item).json()["status"] == "PENDING_APPROVAL"
    assert decision(client, supervisor, item).json()["detail"]["code"] == "SELF_DECISION"
    assert db.get(ApprovalDecision, item["id"]) is None


def test_pending_request_expires_at_48_hours(client, db, login):
    staff = login()
    item = draft(client, staff)
    assert submit(client, staff, item).status_code == 200
    app.dependency_overrides[now] = lambda: FIXED_TIME + timedelta(hours=48)
    expired = decision(client, login("supervisor.york"), item)
    assert expired.json()["detail"]["code"] == "REQUEST_EXPIRED"
    assert db.get(ExecutionJob, item["id"]) is None


@pytest.mark.parametrize(("change", "outcome"), [
    ("expired", "APPROVAL_EXPIRED"),
    ("role", "AUTHORISATION_CHANGED"),
    ("reservation", "RESERVATION_OR_POLICY_CHANGED"),
])
def test_executor_rechecks_live_approval_and_reservation(client, db, login, change, outcome):
    item = approved(client, login)
    current_time = FIXED_TIME
    if change == "expired":
        current_time += timedelta(hours=24)
    if change == "role":
        db.scalar(select(User).where(User.username == "supervisor.york")).role = "staff"
    if change == "reservation":
        db.get(Reservation, "DEMO-EXCEPTION").revision += 1
    db.commit()
    claim = claim_job(db, current_time)
    result = execute_ticket(db, item["id"], claim.revision, claim.execution_key, lambda: current_time)
    assert result.status == "NEEDS_REVIEW"
    finish_job(db, claim, result, current_time)
    assert db.get(ExceptionRequest, item["id"]).outcome == outcome
    assert db.get(Ticket, item["id"]) is None


def test_three_transient_failures_are_bounded_and_backed_off(client, db, login):
    item = approved(client, login)
    current_time = FIXED_TIME
    for delay in (2, 4, 8):
        claim = claim_job(db, current_time)
        assert claim.request_id == item["id"]
        finish_job(db, claim, None, current_time)
        assert claim_job(db, current_time) is None
        current_time += timedelta(seconds=delay)
    job = db.get(ExecutionJob, item["id"])
    assert job.attempts == 3 and job.state == "FAILED"
    assert db.get(ExceptionRequest, item["id"]).outcome == "EXECUTION_ATTEMPTS_EXHAUSTED"


def test_concurrent_mcp_replay_and_unacknowledged_job_recovery(test_engine):
    if test_engine.dialect.name != "postgresql":
        pytest.skip("Concurrent MCP subprocesses require PostgreSQL.")
    reference = "TEST-" + uuid4().hex[:23].upper()
    current_time = now()
    claim_time = current_time + timedelta(minutes=5)
    with Session(test_engine) as db:
        seed(db, current_time)
        source = db.get(Reservation, "DEMO-EXCEPTION")
        reservation = Reservation(
            reference=reference, property_code="YORK", rate_plan="flexible", status="confirmed",
            confirmed_at=source.confirmed_at, check_in=current_time + timedelta(hours=36),
            booked_policy_version=source.booked_policy_version,
        )
        db.add(reservation)
        db.flush()
        staff = db.scalar(select(User).where(User.username == "staff.york"))
        supervisor = db.scalar(select(User).where(User.username == "supervisor.york"))
        chunk_id = db.scalar(select(PolicyChunk.id).where(
            PolicyChunk.version_id == source.booked_policy_version, PolicyChunk.section_id == "exception-review"
        ))
        enquiry_id, correlation_id = str(uuid4()), str(uuid4())
        enquiry = Enquiry(id=enquiry_id, actor_id=staff.id, reservation_reference=reference, reservation_revision=1,
                          decision="EXCEPTION_REVIEW", policy_version_id=reservation.booked_policy_version,
                          citation_ids=[chunk_id], created_at=current_time)
        db.add(enquiry)
        db.flush()
        item = create_draft(db, staff, enquiry, reservation, "Synthetic review.", current_time, correlation_id)
        request_id = item.id
        item.status = "PENDING_APPROVAL"
        db.flush()
        record_decision(db, item, supervisor, "approve", "Synthetic approval.", current_time, correlation_id)
        db.flush()
        db.get(ExecutionJob, request_id).available_at = claim_time
        db.commit()

    try:
        with Session(test_engine) as db:
            claim = claim_job(db, claim_time)
            assert claim.request_id == request_id
        url = test_engine.url.render_as_string(hide_password=False)

        async def replay():
            arguments = {"request_id": claim.request_id, "revision": claim.revision, "execution_key": claim.execution_key}
            replies = await asyncio.gather(*(call_local_tool(
                executor_process(url), "create_exception_ticket", arguments, 15
            ) for _ in range(2)))
            return [TicketResult.model_validate(reply) for reply in replies]

        results = asyncio.run(replay())
        assert {result.status for result in results} == {"CREATED", "REPLAY"}
        assert results[0].ticket_reference == results[1].ticket_reference

        # A new worker sees the committed ticket after the original lease expires.
        with Session(test_engine) as recovered:
            assert claim_job(recovered, claim_time + CLAIM_LIFETIME) is None
            assert recovered.get(ExecutionJob, request_id).state == "DONE"
            assert recovered.get(Ticket, request_id).reference == results[0].ticket_reference
            assert recovered.scalar(select(func.count()).select_from(Ticket).where(Ticket.request_id == request_id)) == 1
    finally:
        with Session(test_engine) as db, db.begin():
            # This committed fixture uses the migration owner and a table lock spanning cleanup.
            db.execute(text("ALTER TABLE exception_revisions DISABLE TRIGGER immutable_exception_revision"))
            for model in (AuditEvent, Ticket, ExecutionJob, ApprovalDecision, ExceptionRevision):
                db.execute(delete(model).where(model.request_id == request_id))
            db.execute(text("ALTER TABLE exception_revisions ENABLE TRIGGER immutable_exception_revision"))
            db.execute(delete(ExceptionRequest).where(ExceptionRequest.id == request_id))
            db.execute(delete(Enquiry).where(Enquiry.id == enquiry_id))
            db.execute(delete(Reservation).where(Reservation.reference == reference))
