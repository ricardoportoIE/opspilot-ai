import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"

PROTECT = """
CREATE OR REPLACE FUNCTION protect_published_policy() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'published' THEN
        {allowed_change}
        RAISE integrity_constraint_violation USING MESSAGE = 'Published policy revisions are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$
"""


def upgrade():
    op.add_column(
        "policy_versions", sa.Column("refund_notice_hours", sa.Integer, nullable=False, server_default=sa.text("48")),
    )
    op.create_check_constraint("policy_notice_window", "policy_versions", "refund_notice_hours BETWEEN 1 AND 720")
    op.execute(PROTECT.format(allowed_change="""
        IF TG_OP = 'UPDATE' THEN
            IF OLD.effective_until IS NULL
                AND NEW.effective_until > statement_timestamp()
                AND (to_jsonb(OLD) - 'effective_until') = (to_jsonb(NEW) - 'effective_until')
                AND NOT EXISTS (
                    SELECT 1 FROM reservations WHERE booked_policy_version = OLD.id
                    AND confirmed_at >= NEW.effective_until
                )
            THEN RETURN NEW;
            END IF;
        END IF;
    """))


def downgrade():
    op.execute(PROTECT.format(allowed_change=""))
    op.drop_constraint("policy_notice_window", "policy_versions", type_="check")
    op.drop_column("policy_versions", "refund_notice_hours")
