import argparse
import os
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .database import Base, engine, now
from .demo_policies import link_booked_policies, seed_policies
from .identity import password_hash
from .mcp_client import ToolUnavailable, write_ticket
from .models import DEMO_ORGANISATION, ExecutionJob, Membership, Organisation, Property, Reservation, Ticket, User
from .providers import FakeProvider, Provider, get_provider

DEMO_PASSWORD = "opspilot-demo"
ACCOUNTS = (
    ("staff.york", "staff", "YORK"),
    ("supervisor.york", "supervisor", "YORK"),
    ("policy.admin", "policy_admin", None),
    ("staff.bath", "staff", "BATH"),
)
RESERVATIONS = (
    ("DEMO-FLEX", "YORK", "flexible", "confirmed", 120),
    ("DEMO-EXCEPTION", "YORK", "flexible", "confirmed", 36),
    ("DEMO-NONREF", "YORK", "non_refundable", "confirmed", 72),
    ("DEMO-REFUNDED", "YORK", "flexible", "refunded", 120),
    ("DEMO-UNKNOWN", "YORK", "flexible", "provisional", 120),
    ("DEMO-BATH", "BATH", "flexible", "confirmed", 120),
    ("DEMO-NEW", "YORK", "flexible", "confirmed", 120),
    ("DEMO-RESTRICTED", "YORK", "non_refundable", "confirmed", 72),
    ("DEMO-LEGACY", "YORK", "flexible", "confirmed", 120),
    ("DEMO-PMS", "YORK", "flexible", "confirmed", 60),
)


def seed(db: Session, current_time, provider: Provider | None = None):
    if not db.get(Organisation, DEMO_ORGANISATION):
        db.add(Organisation(code=DEMO_ORGANISATION, name="OpsPilot Demo"))
        db.flush()
    for code, name in (("YORK", "York Minster Hotel"), ("BATH", "Bath Crescent Hotel")):
        if not db.get(Property, code):
            db.add(Property(code=code, name=name))
    db.flush()
    for username, role, property_code in ACCOUNTS:
        user = db.scalar(select(User).where(User.username == username))
        if not user:
            user = User(username=username, role=role, password_hash=password_hash(DEMO_PASSWORD))
            db.add(user)
            db.flush()
        if property_code and not db.get(Membership, (user.id, property_code)):
            db.add(Membership(user_id=user.id, property_code=property_code))
    for reference, property_code, rate_plan, status, hours in RESERVATIONS:
        reservation = db.get(Reservation, reference)
        if reservation is None:
            hours_since_booking = 1 if reference in {"DEMO-NEW", "DEMO-RESTRICTED"} else 24
            db.add(Reservation(reference=reference, property_code=property_code, rate_plan=rate_plan,
                               status=status, confirmed_at=current_time - timedelta(hours=hours_since_booking),
                               check_in=current_time + timedelta(hours=hours), total_minor_units=24000, currency="GBP"))
        elif reservation.property_code == property_code and reservation.total_minor_units is None:
            reservation.total_minor_units = 24000
            reservation.currency = "GBP"
    db.flush()
    seed_policies(db, current_time, provider or FakeProvider())
    link_booked_policies(db, [reference for reference, *_ in RESERVATIONS])
    db.commit()


def main():
    parser = argparse.ArgumentParser(description="Manage synthetic local demonstration data.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Add missing synthetic data.")
    commands.add_parser("reset", help="Replace the synthetic demo data and its workflow history.")
    replay_parser = commands.add_parser("replay", help="Verify a completed synthetic ticket by replaying its job.")
    replay_parser.add_argument("--request-id", type=UUID, required=True)
    args = parser.parse_args()
    if os.getenv("OPSPILOT_DEMO", "").casefold() != "true" or engine.url.database != "opspilot_demo":
        parser.error("This command requires OPSPILOT_DEMO=true and a database named opspilot_demo.")
    if engine.dialect.name != "postgresql":
        parser.error("The demonstration requires PostgreSQL.")
    if args.command == "replay":
        request_id = str(args.request_id)
        with Session(engine) as db:
            ticket = db.get(Ticket, request_id)
            job = db.get(ExecutionJob, request_id)
            if not ticket or not job or ticket.execution_key != job.execution_key:
                replay_parser.error("Choose a completed synthetic ticket.")
            reference = ticket.reference
            revision = ticket.revision
            execution_key = job.execution_key
        try:
            result = write_ticket(request_id, revision, execution_key)
        except ToolUnavailable:
            replay_parser.error("The ticket service is temporarily unavailable.")
        if result.status != "REPLAY" or result.ticket_reference != reference:
            replay_parser.error("The existing ticket could not be verified.")
        print(f"Replay returned {reference}.")
        return
    with Session(engine) as db:
        if args.command == "reset":
            tables = ", ".join(engine.dialect.identifier_preparer.quote(table.name) for table in Base.metadata.sorted_tables)
            db.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY"))
        seed(db, now(), get_provider())
    print("Synthetic demonstration accounts (shared demo password: opspilot-demo)")
    for username, role, property_code in ACCOUNTS:
        print(f"  {username:<20} {role:<15} {property_code or ''}")
    print("Synthetic reservation references")
    for reference, property_code, rate_plan, status, _ in RESERVATIONS:
        print(f"  {reference:<20} {property_code:<8} {rate_plan:<16} {status}")


if __name__ == "__main__":
    main()
