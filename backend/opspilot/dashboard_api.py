from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select, union_all

from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible
from .models import ApprovalDecision, ExceptionRequest, SupportCase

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
    ])
