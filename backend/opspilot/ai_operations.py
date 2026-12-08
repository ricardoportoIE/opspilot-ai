import os
from datetime import datetime

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .database import as_utc
from .identity import fail
from .models import AIEnquiryBudget

FALLBACKS = ("AI_BUDGET_EXHAUSTED", "MODEL_UNAVAILABLE", "RETRIEVAL_UNAVAILABLE")


def reserve_enquiry(db: Session, property_code: str, current_time: datetime) -> bool:
    try:
        limit = int(os.getenv("OPSPILOT_DAILY_AI_ENQUIRY_LIMIT", "0"))
        if not 0 <= limit <= 1_000_000:
            raise ValueError
    except ValueError:
        raise fail(503, "AI_LIMIT_UNAVAILABLE", "The assessment limit is temporarily unavailable.") from None
    if limit == 0:
        return True
    budget = AIEnquiryBudget
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(budget).values(property_code=property_code, utc_day=as_utc(current_time).date(), enquiries=1)
    allocation = db.scalar(statement.on_conflict_do_update(
        index_elements=[budget.property_code, budget.utc_day], set_={"enquiries": budget.enquiries + 1},
        where=budget.enquiries < limit,
    ).returning(budget.enquiries))
    db.commit()
    return allocation is not None
