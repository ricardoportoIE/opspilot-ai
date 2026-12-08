from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .database import as_utc
from .identity import token_digest
from .models import SignInRateLimit

WINDOW_SECONDS = 300


def admit(db: Session, request: Request, current_time: datetime, action: str, username: str | None = None):
    seconds = int(as_utc(current_time).timestamp())
    window = seconds // WINDOW_SECONDS
    table = SignInRateLimit
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    peer = request.client.host if request.client else "unknown"
    limits = [(f"{action}:peer:{peer}", 120 if action == "password" else 40)]
    if username is not None:
        limits.append((f"{action}:account:{username.casefold()}", 10))
    db.execute(delete(table).where(table.window < window - 1))
    rotated = table.window < window
    for label, limit in limits:
        add = insert(table).values(key=token_digest(label), window=window, attempts=1)
        consumed = db.scalar(add.on_conflict_do_update(
            index_elements=[table.key],
            set_={"window": window, "attempts": case((rotated, 1), else_=table.attempts + 1)},
            where=or_(rotated, (table.window == window) & (table.attempts < limit)),
        ).returning(table.attempts))
        if consumed is None:
            db.commit()
            raise HTTPException(429, {"code": "SIGN_IN_LIMIT", "message": "Too many sign-in attempts. Try again shortly."},
                                headers={"Retry-After": str(WINDOW_SECONDS - seconds % WINDOW_SECONDS)})
    db.commit()


def clear_account_limit(db: Session, username: str):
    db.execute(delete(SignInRateLimit).where(SignInRateLimit.key == token_digest(f"password:account:{username.casefold()}")))
    db.commit()
