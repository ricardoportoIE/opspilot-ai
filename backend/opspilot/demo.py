import argparse
import os
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import engine, now
from .demo_policies import link_booked_policies, seed_policies
from .identity import password_hash
from .models import Membership, Property, Reservation, User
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
)


def seed(db: Session, current_time, provider: Provider | None = None):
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
        if not db.get(Reservation, reference):
            hours_since_booking = 1 if reference in {"DEMO-NEW", "DEMO-RESTRICTED"} else 24
            db.add(Reservation(reference=reference, property_code=property_code, rate_plan=rate_plan,
                               status=status, confirmed_at=current_time - timedelta(hours=hours_since_booking),
                               check_in=current_time + timedelta(hours=hours)))
    db.flush()
    seed_policies(db, current_time, provider or FakeProvider())
    link_booked_policies(db, [reference for reference, *_ in RESERVATIONS])
    db.commit()


def main():
    parser = argparse.ArgumentParser(description="Manage synthetic local demonstration data.")
    parser.add_argument("command", choices=["seed"])
    parser.parse_args()
    if os.getenv("OPSPILOT_DEMO", "").casefold() != "true" or engine.url.database != "opspilot_demo":
        parser.error("Seeding requires OPSPILOT_DEMO=true and a database named opspilot_demo.")
    with Session(engine) as db:
        seed(db, now(), get_provider())
    print("Synthetic demonstration accounts (shared demo password: opspilot-demo)")
    for username, role, property_code in ACCOUNTS:
        print(f"  {username:<20} {role:<15} {property_code or ''}")
    print("Synthetic reservation references")
    for reference, property_code, rate_plan, status, _ in RESERVATIONS:
        print(f"  {reference:<20} {property_code:<8} {rate_plan:<16} {status}")


if __name__ == "__main__":
    main()
