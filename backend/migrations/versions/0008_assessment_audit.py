import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.create_table(
        "assessment_audits",
        sa.Column("enquiry_id", sa.String(36), sa.ForeignKey("enquiries.id"), primary_key=True),
        sa.Column("property_code", sa.String(20), sa.ForeignKey("properties.code"), nullable=False),
        sa.Column("policy_version_id", sa.Integer, sa.ForeignKey("policy_versions.id")),
        sa.Column("chat_model", sa.String(100), nullable=False),
        sa.Column("embedding_model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(80), nullable=False),
        sa.Column("model_attempted", sa.Boolean, nullable=False),
        sa.Column("retrieved_ids", sa.JSON, nullable=False),
        sa.Column("correlation_id", sa.String(36), nullable=False),
    )
    op.create_index("ix_assessment_audits_property_code", "assessment_audits", ["property_code"])


def downgrade():
    op.drop_table("assessment_audits")
