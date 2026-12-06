import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "policies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("property_code", sa.String(20), sa.ForeignKey("properties.code"), nullable=False),
        sa.Column("rate_plan", sa.String(30), nullable=False),
        sa.UniqueConstraint("property_code", "rate_plan", name="policy_scope"),
    )
    op.create_index("ix_policies_property_code", "policies", ["property_code"])
    op.create_table(
        "policy_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("policy_id", sa.Integer, sa.ForeignKey("policies.id"), nullable=False),
        sa.Column("label", sa.String(40), nullable=False),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("visibility", sa.String(15), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_until", sa.DateTime(timezone=True)),
        sa.Column("markdown", sa.Text, nullable=False),
        sa.Column("embedding_model", sa.String(100)),
        sa.UniqueConstraint("policy_id", "label", name="policy_version_label"),
        sa.CheckConstraint("status in ('draft', 'published')", name="policy_version_status"),
        sa.CheckConstraint("visibility in ('property', 'supervisor')", name="policy_version_visibility"),
        sa.CheckConstraint("effective_until is null or effective_until > effective_from", name="policy_version_window"),
    )
    op.create_index("ix_policy_versions_policy_id", "policy_versions", ["policy_id"])
    op.execute("""
        ALTER TABLE policy_versions ADD CONSTRAINT published_policy_windows EXCLUDE USING gist
        (policy_id WITH =, tstzrange(effective_from, effective_until, '[)') WITH &&)
        WHERE (status = 'published')
    """)
    op.execute("""
        CREATE FUNCTION protect_published_policy() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status = 'published' THEN
                RAISE integrity_constraint_violation USING MESSAGE = 'Published policy versions are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER published_policy_immutable BEFORE UPDATE OR DELETE ON policy_versions
        FOR EACH ROW EXECUTE FUNCTION protect_published_policy()
    """)
    op.create_table(
        "policy_chunks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("policy_versions.id"), nullable=False),
        sa.Column("section_id", sa.String(80), nullable=False),
        sa.Column("heading", sa.String(150), nullable=False),
        sa.Column("passage", sa.Text, nullable=False),
        sa.Column("embedding", Vector(128), nullable=False),
        sa.UniqueConstraint("version_id", "section_id", name="policy_version_section"),
    )
    op.create_index("ix_policy_chunks_version_id", "policy_chunks", ["version_id"])
    op.execute("""
        CREATE INDEX ix_policy_chunks_fts ON policy_chunks USING gin
        (to_tsvector('english', heading || ' ' || passage))
    """)
    op.execute("""
        CREATE FUNCTION protect_published_chunk() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM policy_versions WHERE status = 'published'
                AND id IN (
                    CASE WHEN TG_OP <> 'INSERT' THEN OLD.version_id END,
                    CASE WHEN TG_OP <> 'DELETE' THEN NEW.version_id END
                )
            ) THEN
                RAISE integrity_constraint_violation USING MESSAGE = 'Published chunks are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER published_chunk_immutable BEFORE INSERT OR UPDATE OR DELETE ON policy_chunks
        FOR EACH ROW EXECUTE FUNCTION protect_published_chunk()
    """)
    op.add_column(
        "reservations", sa.Column("booked_policy_version", sa.Integer, sa.ForeignKey("policy_versions.id"))
    )
    op.create_index("ix_reservations_booked_policy_version", "reservations", ["booked_policy_version"])
    op.create_table(
        "enquiries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reservation_reference", sa.String(32), sa.ForeignKey("reservations.reference"), nullable=False),
        sa.Column("reservation_revision", sa.Integer, nullable=False),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("policy_version_id", sa.Integer, sa.ForeignKey("policy_versions.id")),
        sa.Column("citation_ids", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("enquiries")
    op.drop_index("ix_reservations_booked_policy_version")
    op.drop_column("reservations", "booked_policy_version")
    op.drop_table("policy_chunks")
    op.drop_table("policy_versions")
    op.drop_table("policies")
    op.execute("DROP FUNCTION protect_published_chunk()")
    op.execute("DROP FUNCTION protect_published_policy()")
