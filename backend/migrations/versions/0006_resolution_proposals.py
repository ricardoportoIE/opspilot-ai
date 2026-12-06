import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.add_column("reservations", sa.Column("total_minor_units", sa.Integer))
    op.add_column("reservations", sa.Column("currency", sa.String(3)))
    op.create_check_constraint(
        "valid_reservation_total", "reservations",
        "(total_minor_units IS NULL AND currency IS NULL) OR "
        "(total_minor_units IS NOT NULL AND currency IS NOT NULL AND total_minor_units BETWEEN 1 AND 99999999 "
        "AND length(currency) = 3 AND substr(currency, 1, 1) BETWEEN 'A' AND 'Z' "
        "AND substr(currency, 2, 1) BETWEEN 'A' AND 'Z' AND substr(currency, 3, 1) BETWEEN 'A' AND 'Z')",
    )
    op.add_column("exception_revisions", sa.Column("proposal", sa.JSON))
    op.execute("""
        CREATE FUNCTION protect_exception_revision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE integrity_constraint_violation USING MESSAGE = 'Exception request revisions are immutable';
        END;
        $$;
        CREATE TRIGGER immutable_exception_revision BEFORE UPDATE OR DELETE ON exception_revisions
        FOR EACH ROW EXECUTE FUNCTION protect_exception_revision();
    """)


def downgrade():
    op.execute("DROP TRIGGER immutable_exception_revision ON exception_revisions")
    op.execute("DROP FUNCTION protect_exception_revision()")
    op.drop_column("exception_revisions", "proposal")
    op.drop_constraint("valid_reservation_total", "reservations", type_="check")
    op.drop_column("reservations", "currency")
    op.drop_column("reservations", "total_minor_units")
