import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .approvals import audit, lock_request
from .database import engine, now
from .execution import TicketResult, existing_ticket
from .mcp_client import ToolUnavailable, write_ticket
from .models import ApprovalDecision, ExecutionJob
from .telemetry import configure, correlated, log_event, span

MAX_ATTEMPTS = 3
CLAIM_LIFETIME = timedelta(seconds=30)


@dataclass(frozen=True)
class Claim:
    request_id: str
    revision: int
    execution_key: str
    token: str
    correlation_id: str


def close_job(job: ExecutionJob, state: str):
    job.claimed_until = None
    job.claim_token = None
    job.state = state


def claim_job(db: Session, current_time: datetime) -> Claim | None:
    job = db.scalar(select(ExecutionJob).where(or_(
        and_(ExecutionJob.state == "QUEUED", ExecutionJob.available_at <= current_time),
        and_(ExecutionJob.state == "CLAIMED", ExecutionJob.claimed_until <= current_time),
    )).order_by(ExecutionJob.available_at, ExecutionJob.request_id).limit(1).with_for_update(skip_locked=True))
    if job is None:
        return None
    item = lock_request(db, job.request_id)
    approval = db.get(ApprovalDecision, job.request_id)
    ticket = existing_ticket(db, item.id, job.execution_key)
    if ticket:
        close_job(job, "DONE")
        audit(db, "EXECUTION_RECOVERED", approval.supervisor_id, current_time, job.correlation_id, item, "worker")
        db.commit()
        return None
    if item.status == "NEEDS_REVIEW" or job.attempts >= MAX_ATTEMPTS:
        if item.status != "NEEDS_REVIEW":
            item.status, item.outcome = "NEEDS_REVIEW", "EXECUTION_ATTEMPTS_EXHAUSTED"
            audit(db, item.outcome, approval.supervisor_id, current_time, job.correlation_id, item, "worker")
        close_job(job, "FAILED")
        db.commit()
        return None
    job.attempts += 1
    job.state = "CLAIMED"
    job.claim_token = str(uuid4())
    job.claimed_until = current_time + CLAIM_LIFETIME
    item.status = "EXECUTING"
    audit(db, "EXECUTION_CLAIMED", approval.supervisor_id, current_time, job.correlation_id, item, "worker")
    claim = Claim(item.id, item.revision, job.execution_key, job.claim_token, job.correlation_id)
    db.commit()
    return claim


def finish_job(db: Session, claim: Claim, result: TicketResult | None, current_time: datetime):
    job = db.scalar(select(ExecutionJob).where(ExecutionJob.request_id == claim.request_id).with_for_update())
    if job is None or job.claim_token != claim.token:
        return
    item = lock_request(db, job.request_id)
    approval = db.get(ApprovalDecision, job.request_id)
    ticket = existing_ticket(db, item.id, claim.execution_key)
    if ticket:
        close_job(job, "DONE")
        if result is None:
            audit(db, "EXECUTION_RECOVERED", approval.supervisor_id, current_time, job.correlation_id, item, "worker")
    elif item.status == "NEEDS_REVIEW":
        close_job(job, "FAILED")
    elif job.attempts >= MAX_ATTEMPTS or (result and result.status == "NOT_ACCESSIBLE"):
        reason = "EXECUTION_DENIED" if result else "EXECUTION_ATTEMPTS_EXHAUSTED"
        item.status, item.outcome = "NEEDS_REVIEW", reason
        close_job(job, "FAILED")
        audit(db, reason, approval.supervisor_id, current_time, job.correlation_id, item, "worker")
    else:
        close_job(job, "QUEUED")
        job.available_at = current_time + timedelta(seconds=2 ** job.attempts)
        audit(db, "EXECUTION_RETRY_SCHEDULED", approval.supervisor_id, current_time, job.correlation_id, item, "worker")
    db.commit()


def process_next():
    with Session(engine) as db:
        claim = claim_job(db, now())
    if claim is None:
        return False
    with correlated(claim.correlation_id), span("execution.job") as trace_span:
        try:
            result = write_ticket(claim.request_id, claim.revision, claim.execution_key)
        except ToolUnavailable:
            result = None
        with Session(engine) as db:
            finish_job(db, claim, result, now())
        outcome = result.status if result else "TOOL_RESPONSE_UNAVAILABLE"
        trace_span.set_attribute("opspilot.outcome", outcome)
        log_event("execution_job", outcome=outcome)
    return True


def main():
    configure("opspilot-worker")
    while True:
        try:
            if process_next():
                continue
        except SQLAlchemyError:
            log_event("execution_store_unavailable")
        time.sleep(1)


if __name__ == "__main__":
    main()
