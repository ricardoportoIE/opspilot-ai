from pathlib import Path
from typing import Annotated
from uuid import uuid4

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .approval_api import router as approval_router
from .case_api import router as case_router
from .dashboard_api import router as dashboard_router
from .decision_details import DecisionDetails, describe
from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible, sign_in, token_digest
from .enquiries import Citation, review
from .mcp_client import ReservationReader, ToolUnavailable, get_reservation_reader
from .models import AuditEvent, Enquiry, LoginSession, Property
from .policy_api import ModelProvider, router as policy_router
from .pms_api import PmsDetails, PmsReader, describe_pms, router as pms_router
from .refunds import EXPLANATIONS, Decision
from .reservation_contract import Reference
from .resolutions import ResolutionOptions
from .telemetry import configure, correlated, log_event, span

configure("opspilot-api")
app = FastAPI(title="OpsPilot AI", version="0.1.0")
app.include_router(policy_router)
app.include_router(approval_router)
app.include_router(case_router)
app.include_router(dashboard_router)
app.include_router(pms_router)
ALEMBIC_CONFIG = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
EXPECTED_REVISION = ScriptDirectory.from_config(ALEMBIC_CONFIG).get_current_head()
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Reader = Annotated[ReservationReader, Depends(get_reservation_reader)]


@app.middleware("http")
async def correlation(request: Request, call_next):
    request.state.correlation_id = str(uuid4())
    with correlated(request.state.correlation_id), span("http.request", method=request.method) as trace_span:
        try:
            response = await call_next(request)
        except SQLAlchemyError:
            response = JSONResponse(status_code=503, content={"detail": {
                "code": "STORE_UNAVAILABLE", "message": "The data service is temporarily unavailable.",
            }})
        except Exception as error:
            log_event("request_failed", error_type=type(error).__name__)
            response = JSONResponse(status_code=500, content={"detail": {
                "code": "SERVICE_UNAVAILABLE", "message": "The service could not complete this request.",
            }})
        route = getattr(request.scope.get("route"), "path", "unmatched")
        trace_span.set_attribute("http.route", route)
        trace_span.set_attribute("http.status_code", response.status_code)
        log_event("http_request", method=request.method, route=route, status=response.status_code)
    response.headers["X-Correlation-ID"] = request.state.correlation_id
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, error: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": {
        "code": "INVALID_INPUT", "message": "Check the details entered and try again."
    }})


class SignIn(BaseModel):
    username: Username
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class EnquiryInput(BaseModel):
    reservation_reference: Reference
    question: Question


class EnquiryResult(BaseModel):
    enquiry_id: str | None = None
    decision: Decision
    explanation: str
    citations: list[Citation] = Field(default_factory=list)
    permitted_next_steps: list[str] = Field(default_factory=list)
    details: DecisionDetails | None = None
    resolution_options: ResolutionOptions | None = None
    pms: PmsDetails | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready(db: Db):
    try:
        if db.scalar(text("select version_num from alembic_version")) != EXPECTED_REVISION:
            raise fail(503, "NOT_READY", "The service is starting.")
    except SQLAlchemyError as error:
        raise fail(503, "NOT_READY", "The service is starting.") from error
    return {"status": "ready"}


@app.post("/api/v1/sessions")
def login(payload: SignIn, db: Db, current_time: Clock):
    token, user = sign_in(db, payload.username, payload.password, current_time)
    return {"token": token, "username": user.username, "role": user.role}


@app.get("/api/v1/me")
def me(actor: Actor, db: Db):
    return {"username": actor.username, "role": actor.role, "properties": assigned_properties(db, actor)}


@app.delete("/api/v1/sessions/current", status_code=204)
def logout(request: Request, actor: Actor, db: Db):
    token = request.headers["Authorization"].partition(" ")[2]
    session = db.get(LoginSession, token_digest(token))
    if session and session.user_id == actor.id:
        db.delete(session)
        db.commit()
    return Response(status_code=204)


@app.post("/api/v1/enquiries", response_model=EnquiryResult)
def enquiry(payload: EnquiryInput, request: Request, actor: Actor, db: Db, current_time: Clock,
            provider: ModelProvider, reader: Reader, pms_reader: PmsReader):
    try:
        reservation = reader(actor.id, payload.reservation_reference)
    except ToolUnavailable:
        db.add(AuditEvent(actor_id=actor.id, event="RESERVATION_TOOL_UNAVAILABLE",
                          correlation_id=request.state.correlation_id, occurred_at=current_time))
        db.commit()
        return EnquiryResult(
            decision=Decision.UNDETERMINED, permitted_next_steps=["manual_review"],
            explanation="The reservation service is temporarily unavailable. Refer this enquiry for manual review.",
        )
    reviewed = review(db, actor, reservation, payload.question, current_time, provider) if reservation else None
    decision = reviewed.decision if reviewed else Decision.NOT_ACCESSIBLE
    enquiry_id = str(uuid4())
    if reviewed:
        db.add(Enquiry(
            id=enquiry_id, actor_id=actor.id, reservation_reference=reservation.reference,
            reservation_revision=reservation.revision, decision=decision, decision_reason=reviewed.reason,
            created_at=current_time,
            policy_version_id=reviewed.citations[0].version_id if reviewed.citations else None,
            citation_ids=[item.chunk_id for item in reviewed.citations],
        ))
    db.add(AuditEvent(actor_id=actor.id, event=decision, correlation_id=request.state.correlation_id,
                      occurred_at=current_time, request_id=enquiry_id if reviewed else None, source="api"))
    db.commit()
    if not reservation:
        raise inaccessible()
    next_steps = {Decision.UNDETERMINED: ["manual_review"], Decision.EXCEPTION_REVIEW: ["create_draft"]}
    property_record = db.get(Property, reservation.property_code)
    details = describe(reservation, reviewed, current_time, property_record.timezone if property_record else "UTC")
    options = ResolutionOptions(total_minor_units=reservation.total_minor_units, currency=reservation.currency) \
        if decision == Decision.EXCEPTION_REVIEW else None
    return EnquiryResult(enquiry_id=enquiry_id, decision=decision, explanation=EXPLANATIONS[decision],
                         citations=reviewed.citations, permitted_next_steps=next_steps.get(decision, []),
                         details=details, resolution_options=options, pms=describe_pms(pms_reader, reservation, actor.role))
