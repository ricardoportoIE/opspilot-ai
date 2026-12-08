import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.create_table(
        "case_reply_drafts",
        sa.Column("case_id", sa.String(36), sa.ForeignKey("support_cases.id"), primary_key=True),
        sa.Column("case_revision", sa.Integer, nullable=False),
        sa.Column("reservation_revision", sa.Integer, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("creator_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("summary", sa.String(400), nullable=False),
        sa.Column("pending_facts", sa.JSON, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
    )
    op.create_table(
        "case_reply_revisions",
        sa.Column("case_id", sa.String(36), sa.ForeignKey("case_reply_drafts.case_id"), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
    )


def downgrade():
    op.drop_table("case_reply_revisions")
    op.drop_table("case_reply_drafts")
