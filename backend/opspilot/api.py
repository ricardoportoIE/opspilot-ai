from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .identity import Actor, Clock, Db, assigned_properties, fail, inaccessible, sign_in, token_digest
from .models import AuditEvent, LoginSession
from .refunds import EXPLANATIONS, Decision, authorised_reservation, decide

app = FastAPI(title="OpsPilot AI", version="0.1.0")
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9-]{1,32}$")]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


@app.middleware("http")
async def correlation(request: Request, call_next):
    request.state.correlation_id = str(uuid4())
    response = await call_next(request)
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
    decision: Decision
    explanation: str
    fixture_preview: bool = True
    citations: list = Field(default_factory=list)
    permitted_next_steps: list[str] = Field(default_factory=list)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready(db: Db):
    try:
        if not db.scalar(text("select version_num from alembic_version")):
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
def enquiry(payload: EnquiryInput, request: Request, actor: Actor, db: Db, current_time: Clock):
    reservation = authorised_reservation(db, actor, payload.reservation_reference)
    decision = decide(reservation, current_time) if reservation else Decision.NOT_ACCESSIBLE
    db.add(AuditEvent(actor_id=actor.id, event=decision, correlation_id=request.state.correlation_id,
                      occurred_at=current_time))
    db.commit()
    if not reservation:
        raise inaccessible()
    return EnquiryResult(decision=decision, explanation=EXPLANATIONS[decision])
