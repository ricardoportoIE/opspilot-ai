import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    for column in ("duration_ms", "input_tokens", "output_tokens"):
        op.add_column("assessment_audits", sa.Column(column, sa.Integer))
    op.add_column("assessment_audits", sa.Column("estimated_cost_usd", sa.Float))
    op.create_table(
        "ai_enquiry_budgets",
        sa.Column("property_code", sa.String(20), sa.ForeignKey("properties.code"), primary_key=True),
        sa.Column("utc_day", sa.Date, primary_key=True),
        sa.Column("enquiries", sa.Integer, nullable=False),
        sa.CheckConstraint("enquiries > 0", name="ai_enquiry_budget_positive"),
    )


def downgrade():
    op.drop_table("ai_enquiry_budgets")
    for column in ("estimated_cost_usd", "output_tokens", "input_tokens", "duration_ms"):
        op.drop_column("assessment_audits", column)
