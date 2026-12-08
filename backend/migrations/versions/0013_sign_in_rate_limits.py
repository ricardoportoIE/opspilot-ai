import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.create_table(
        "sign_in_rate_limits",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("window", sa.Integer, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
    )
    op.create_index("ix_sign_in_rate_limits_window", "sign_in_rate_limits", ["window"])


def downgrade():
    op.drop_table("sign_in_rate_limits")
