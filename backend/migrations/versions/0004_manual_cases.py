import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.add_column("enquiries", sa.Column("decision_reason", sa.String(64)))
    op.create_table(
        "support_cases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("enquiry_id", sa.String(36), sa.ForeignKey("enquiries.id"), nullable=False),
        sa.Column("reservation_reference", sa.String(32), sa.ForeignKey("reservations.reference"), nullable=False),
        sa.Column("property_code", sa.String(20), sa.ForeignKey("properties.code"), nullable=False),
        sa.Column("requester_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assignee_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('OPEN', 'IN_REVIEW', 'WAITING_INFORMATION', 'RESOLVED')", name="support_case_status",
        ),
        sa.CheckConstraint("(status = 'OPEN') = (assignee_id IS NULL)", name="support_case_assignment"),
        sa.CheckConstraint("(status = 'RESOLVED') = (resolved_at IS NOT NULL)", name="support_case_resolution"),
    )
    op.create_index(
        "uq_open_case_reservation", "support_cases", ["reservation_reference"], unique=True,
        postgresql_where=sa.text("status <> 'RESOLVED'"),
    )
    op.create_index("ix_support_case_queue", "support_cases", ["property_code", "status", "opened_at"])
    op.create_table(
        "support_case_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("support_cases.id"), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("note", sa.String(1000)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correlation_id", sa.String(36), nullable=False),
    )
    op.create_index("ix_support_case_history", "support_case_events", ["case_id", "id"])


def downgrade():
    op.drop_table("support_case_events")
    op.drop_table("support_cases")
    op.drop_column("enquiries", "decision_reason")
