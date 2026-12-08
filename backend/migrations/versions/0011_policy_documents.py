import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    op.create_table(
        "policy_document_imports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("property_code", sa.String(20), sa.ForeignKey("properties.code"), nullable=False),
        sa.Column("filename", sa.String(120), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("anchors", sa.JSON, nullable=False),
    )
    op.add_column("policy_versions", sa.Column("document_import_id", sa.String(36)))
    op.create_foreign_key("fk_policy_version_import", "policy_versions", "policy_document_imports",
                          ["document_import_id"], ["id"])
    op.add_column("policy_chunks", sa.Column("source_name", sa.String(120)))
    op.add_column("policy_chunks", sa.Column("source_location", sa.String(40)))


def downgrade():
    op.drop_column("policy_chunks", "source_location")
    op.drop_column("policy_chunks", "source_name")
    op.drop_constraint("fk_policy_version_import", "policy_versions", type_="foreignkey")
    op.drop_column("policy_versions", "document_import_id")
    op.drop_table("policy_document_imports")
