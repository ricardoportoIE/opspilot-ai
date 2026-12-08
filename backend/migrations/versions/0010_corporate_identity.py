import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.create_table("organisations", sa.Column("code", sa.String(20), primary_key=True),
                    sa.Column("name", sa.String(100), nullable=False))
    op.execute("INSERT INTO organisations (code, name) VALUES ('DEMO', 'OpsPilot Demo')")
    for table, key in (("users", "id"), ("properties", "code"), ("property_memberships", None)):
        op.add_column(table, sa.Column("organisation_code", sa.String(20), nullable=False, server_default=sa.text("'DEMO'")))
        if key:
            op.create_foreign_key(f"fk_{table}_organisation", table, "organisations", ["organisation_code"], ["code"])
            op.create_unique_constraint(f"uq_{table}_organisation", table, [key, "organisation_code"])
    op.create_foreign_key("fk_membership_user_organisation", "property_memberships", "users",
                          ["user_id", "organisation_code"], ["id", "organisation_code"])
    op.create_foreign_key("fk_membership_property_organisation", "property_memberships", "properties",
                          ["property_code", "organisation_code"], ["code", "organisation_code"])
    op.create_table(
        "oidc_identities",
        sa.Column("issuer", sa.String(255), primary_key=True),
        sa.Column("subject", sa.String(255), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False, unique=True),
    )
    op.create_table(
        "oidc_attempts",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("browser_hash", sa.String(64), nullable=False),
        sa.Column("nonce", sa.String(100), nullable=False),
        sa.Column("verifier", sa.String(100), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "oidc_exchanges",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    for table in ("oidc_exchanges", "oidc_attempts", "oidc_identities"):
        op.drop_table(table)
    op.drop_constraint("fk_membership_property_organisation", "property_memberships", type_="foreignkey")
    op.drop_constraint("fk_membership_user_organisation", "property_memberships", type_="foreignkey")
    op.drop_column("property_memberships", "organisation_code")
    for table in ("properties", "users"):
        op.drop_constraint(f"uq_{table}_organisation", table, type_="unique")
        op.drop_constraint(f"fk_{table}_organisation", table, type_="foreignkey")
        op.drop_column(table, "organisation_code")
    op.drop_table("organisations")
