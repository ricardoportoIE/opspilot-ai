import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.add_column("reservations", sa.Column("pms_source", sa.String(20)))
    op.add_column("reservations", sa.Column("last_synced_at", sa.DateTime(timezone=True)))
    op.add_column("reservations", sa.Column("pms_sync_sequence", sa.Integer, nullable=False, server_default=sa.text("0")))
    op.create_check_constraint(
        "valid_pms_sync_state", "reservations",
        "(pms_source IS NULL AND last_synced_at IS NULL AND pms_sync_sequence = 0) OR "
        "(pms_source IS NOT NULL AND pms_source IN ('fixture', 'opera_cloud') AND last_synced_at IS NOT NULL "
        "AND pms_sync_sequence > 0)",
    )


def downgrade():
    op.drop_constraint("valid_pms_sync_state", "reservations", type_="check")
    for column in ("pms_sync_sequence", "last_synced_at", "pms_source"):
        op.drop_column("reservations", column)
