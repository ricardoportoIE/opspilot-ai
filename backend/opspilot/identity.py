import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import as_utc, get_db, now
from .http_security import SAFE_METHODS, browser_origin, browser_session_cookie, require_browser_origin
from .models import LoginSession, Membership, Property, User

Db = Annotated[Session, Depends(get_db)]
Clock = Annotated[datetime, Depends(now)]
bearer = HTTPBearer(auto_error=False)


def fail(status: int, code: str, message: str) -> HTTPException:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return HTTPException(status, {"code": code, "message": message}, headers=headers)


def inaccessible() -> HTTPException:
    return fail(404, "NOT_ACCESSIBLE", "This record is unavailable to you.")


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=64 * 1024**2, dklen=32
    )
    return f"{salt}:{digest.hex()}"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def sign_in(db: Session, username: str, password: str, current_time: datetime) -> tuple[str, User]:
    user = db.scalar(select(User).where(User.username == username.casefold()))
    salt = user.password_hash.split(":")[0] if user else "0" * 32
    candidate = password_hash(password, salt)
    if not user or not user.active or not hmac.compare_digest(candidate, user.password_hash):
        raise fail(401, "INVALID_CREDENTIALS", "Check your username and password.")
    return issue_session(db, user, current_time), user


def issue_session(db: Session, user: User, current_time: datetime) -> str:
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(
        token_digest=token_digest(token), user_id=user.id, expires_at=current_time + timedelta(hours=8)
    ))
    db.commit()
    return token


def current_user(
    request: Request, db: Db, current_time: Clock,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    browser = credentials is None
    if browser and browser_origin() is None:
        raise fail(401, "SIGN_IN_REQUIRED", "Sign in to continue.")
    token = request.cookies.get(browser_session_cookie(), "") if browser else credentials.credentials
    digest = token_digest(token) if re.fullmatch(r"[a-zA-Z0-9_-]{43}", token) else None
    session = db.get(LoginSession, digest) if digest else None
    user = db.get(User, session.user_id) if session and as_utc(session.expires_at) > current_time else None
    if not user or not user.active:
        raise fail(401, "SIGN_IN_REQUIRED", "Sign in to continue.")
    if browser and request.method not in SAFE_METHODS:
        require_browser_origin(request)
    request.state.session_digest = digest
    request.state.browser_session = browser
    return user


Actor = Annotated[User, Depends(current_user)]


def assigned_properties(db: Session, user: User) -> list[str]:
    properties = select(Property.code).where(Property.organisation_code == user.organisation_code)
    if user.role != "policy_admin":
        properties = properties.join(Membership, Membership.property_code == Property.code).where(
            Membership.user_id == user.id, Membership.organisation_code == user.organisation_code,
        )
    return list(db.scalars(properties.order_by(Property.code)))


def property_access(db: Session, user: User, property_code: str, roles=("staff", "supervisor")) -> bool:
    if not user.active or user.role not in roles:
        return False
    membership = db.get(Membership, (user.id, property_code))
    return membership is not None and membership.organisation_code == user.organisation_code
