from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select, union_all

from .ai_operations import FALLBACKS
from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible
from .models import ApprovalDecision, AssessmentAudit, Enquiry, ExceptionRequest, SupportCase

router = APIRouter(prefix="/api/v1", tags=["Operations dashboard"])
CASE_SLA_HOURS = 24
PropertyCode = Annotated[str, StringConstraints(min_length=1, max_length=16)]


class PropertyMetrics(BaseModel):
    property_code: str
    open_cases: int
    overdue_cases: int
    decisions: int
    mean_decision_seconds: int | None


class Dashboard(BaseModel):
    as_of: datetime
    days: int
    case_sla_hours: int
    properties: list[PropertyMetrics]
    assessments: list["AssessmentMetrics"]


class AssessmentMetrics(BaseModel):
    property_code: str
    enquiries: int = 0
    model_attempts: int = 0
    manual_fallbacks: int = 0
    mean_duration_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: float | None = None


def assessment_metrics(db: Db, properties: list[str], start: datetime, end: datetime) -> list[AssessmentMetrics]:
    audit = AssessmentAudit
    rows = db.execute(select(
        audit.property_code,
        func.count().label("enquiries"),
        func.count().filter(audit.model_attempted).label("model_attempts"),
        func.count().filter(Enquiry.decision_reason.in_(FALLBACKS)).label("manual_fallbacks"),
        func.avg(audit.duration_ms).label("mean_duration_ms"),
        func.sum(audit.input_tokens).label("input_tokens"),
        func.sum(audit.output_tokens).label("output_tokens"),
        func.sum(audit.estimated_cost_usd).label("estimated_cost_usd"),
    ).join(Enquiry, Enquiry.id == audit.enquiry_id).where(
        audit.property_code.in_(properties), Enquiry.created_at.between(start, end),
    ).group_by(audit.property_code)).mappings()
    observed = {}
    for row in rows:
        mean = round(row["mean_duration_ms"]) if row["mean_duration_ms"] is not None else None
        observed[row["property_code"]] = AssessmentMetrics(**{**row, "mean_duration_ms": mean})
    return [observed.get(code, AssessmentMetrics(property_code=code)) for code in properties]


@router.get("/operations-dashboard", response_model=Dashboard)
def dashboard(
    actor: Actor, db: Db, current_time: Clock, days: Annotated[Literal["7", "30"], Query()] = "7",
    property_code: PropertyCode | None = None,
):
    if actor.role != "supervisor":
        raise fail(403, "ACCESS_DENIED", "The operations dashboard requires a supervisor account.")
    properties = assigned_properties(db, actor)
    if property_code is not None:
        if property_code not in properties:
            raise inaccessible()
        properties = [property_code]

    due = current_time - timedelta(hours=CASE_SLA_HOURS)
    open_cases = {
        row.property_code: (row.total, row.overdue)
        for row in db.execute(select(
            SupportCase.property_code,
            func.count().label("total"),
            func.count().filter(SupportCase.opened_at <= due).label("overdue"),
        ).where(
            SupportCase.property_code.in_(properties),
            SupportCase.status != "RESOLVED",
            SupportCase.opened_at <= current_time,
        ).group_by(SupportCase.property_code))
    }

    start = current_time - timedelta(days=int(days))
    decisions = union_all(
        select(SupportCase.property_code, SupportCase.opened_at.label("entered_at"),
               SupportCase.resolved_at.label("decided_at")).where(
            SupportCase.property_code.in_(properties), SupportCase.resolved_at.between(start, current_time),
            SupportCase.resolved_at >= SupportCase.opened_at,
        ),
        select(ExceptionRequest.property_code, ExceptionRequest.created_at, ApprovalDecision.decided_at)
        .join(ApprovalDecision, ApprovalDecision.request_id == ExceptionRequest.id).where(
            ExceptionRequest.property_code.in_(properties), ApprovalDecision.decided_at.between(start, current_time),
            ApprovalDecision.decided_at >= ExceptionRequest.created_at,
        ),
    ).subquery()
    entered, decided = decisions.c.entered_at, decisions.c.decided_at
    duration = func.extract("epoch", decided - entered)
    if db.get_bind().dialect.name == "sqlite":
        duration = (func.julianday(decided) - func.julianday(entered)) * 86400
    observed = {
        row.property_code: (row.total, round(row.mean_seconds))
        for row in db.execute(select(decisions.c.property_code, func.count().label("total"),
                                     func.avg(duration).label("mean_seconds"))
                              .group_by(decisions.c.property_code))
    }
    return Dashboard(as_of=current_time, days=int(days), case_sla_hours=CASE_SLA_HOURS, properties=[
        PropertyMetrics(property_code=code, open_cases=open_cases.get(code, (0, 0))[0],
                        overdue_cases=open_cases.get(code, (0, 0))[1],
                        decisions=observed.get(code, (0, None))[0],
                        mean_decision_seconds=observed.get(code, (0, None))[1])
        for code in properties
    ], assessments=assessment_metrics(db, properties, start, current_time))
