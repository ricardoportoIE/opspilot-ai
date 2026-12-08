import argparse
import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import engine
from .identity import password_hash
from .models import Membership, OIDCIdentity, Organisation, Property, User
from .oidc import get_oidc


def main():
    parser = argparse.ArgumentParser(description="Provision an organisation, property and corporate account.")
    parser.add_argument("--organisation", required=True)
    parser.add_argument("--organisation-name", required=True)
    parser.add_argument("--property", required=True)
    parser.add_argument("--property-name", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--role", required=True, choices=["staff", "supervisor", "policy_admin"])
    args = parser.parse_args()
    if not all(re.fullmatch(r"[A-Z0-9-]{1,16}", code) for code in (args.organisation, args.property)):
        parser.error("Use uppercase organisation and property codes of up to 16 characters.")
    if not re.fullmatch(r"[a-z0-9._-]{1,80}", args.username) or not 1 <= len(args.subject) <= 255:
        parser.error("Supply a local username and a valid identity provider subject.")
    if not all(1 <= len(name.strip()) <= 100 for name in (args.organisation_name, args.property_name)):
        parser.error("Organisation and property names must be between 1 and 100 characters.")
    config = get_oidc()
    if config is None:
        parser.error("Configure a valid corporate identity provider before provisioning an account.")
    with Session(engine) as db, db.begin():
        organisation = db.get(Organisation, args.organisation)
        if organisation is None:
            db.add(Organisation(code=args.organisation, name=args.organisation_name))
            db.flush()
        property_record = db.get(Property, args.property)
        if property_record and property_record.organisation_code != args.organisation:
            parser.error("That property code belongs to another organisation.")
        if property_record is None:
            db.add(Property(code=args.property, name=args.property_name, organisation_code=args.organisation))
        existing_identity = db.get(OIDCIdentity, (config.issuer, args.subject))
        user = db.scalar(select(User).where(User.username == args.username))
        if user is not None:
            if (existing_identity is None or existing_identity.user_id != user.id
                    or user.organisation_code != args.organisation or user.role != args.role):
                parser.error("The username is already assigned to another account, organisation or role.")
        elif existing_identity is not None:
            parser.error("That corporate identity is already linked to an account.")
        else:
            user = User(username=args.username, role=args.role, organisation_code=args.organisation,
                        password_hash=password_hash(secrets.token_urlsafe(48)))
            db.add(user)
            db.flush()
            db.add(OIDCIdentity(issuer=config.issuer, subject=args.subject, user_id=user.id))
        if user.role != "policy_admin" and db.get(Membership, (user.id, args.property)) is None:
            db.add(Membership(user_id=user.id, property_code=args.property, organisation_code=args.organisation))
    print("Corporate account provisioned.")


if __name__ == "__main__":
    main()
