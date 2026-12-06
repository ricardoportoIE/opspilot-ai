from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""
        CREATE TABLE exception_requests (
            id varchar(36) PRIMARY KEY,
            enquiry_id varchar(36) NOT NULL REFERENCES enquiries(id),
            reservation_reference varchar(32) NOT NULL REFERENCES reservations(reference),
            property_code varchar(20) NOT NULL REFERENCES properties(code),
            requester_id integer NOT NULL REFERENCES users(id),
            policy_version_id integer NOT NULL REFERENCES policy_versions(id),
            reservation_revision integer NOT NULL,
            revision integer NOT NULL CHECK (revision > 0),
            status varchar(24) NOT NULL CHECK (status IN (
                'DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'EXECUTING', 'TICKET_CREATED',
                'REJECTED', 'EXPIRED', 'NEEDS_REVIEW'
            )),
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            outcome varchar(40)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_active_exception_reservation ON exception_requests (reservation_reference)
        WHERE status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'EXECUTING')
    """)
    op.execute("CREATE INDEX ix_exception_queue ON exception_requests (property_code, status, expires_at)")
    op.execute("""
        CREATE TABLE exception_revisions (
            request_id varchar(36) REFERENCES exception_requests(id),
            revision integer,
            reason varchar(1000) NOT NULL,
            PRIMARY KEY (request_id, revision)
        )
    """)
    op.execute("""
        CREATE TABLE approval_decisions (
            request_id varchar(36) PRIMARY KEY,
            revision integer NOT NULL,
            supervisor_id integer NOT NULL REFERENCES users(id),
            decision varchar(8) NOT NULL CHECK (decision IN ('approve', 'reject')),
            reason varchar(1000) NOT NULL,
            decided_at timestamptz NOT NULL,
            expires_at timestamptz,
            FOREIGN KEY (request_id, revision) REFERENCES exception_revisions(request_id, revision)
        )
    """)
    op.execute("""
        CREATE TABLE execution_jobs (
            request_id varchar(36) PRIMARY KEY REFERENCES approval_decisions(request_id),
            execution_key varchar(36) NOT NULL UNIQUE,
            correlation_id varchar(36) NOT NULL,
            state varchar(12) NOT NULL CHECK (state IN ('QUEUED', 'CLAIMED', 'DONE', 'FAILED')),
            available_at timestamptz NOT NULL,
            claimed_until timestamptz,
            claim_token varchar(36),
            attempts integer NOT NULL CHECK (attempts BETWEEN 0 AND 3)
        )
    """)
    op.execute("CREATE INDEX ix_job_due ON execution_jobs (state, available_at, claimed_until)")
    op.execute("""
        CREATE TABLE tickets (
            request_id varchar(36) PRIMARY KEY REFERENCES approval_decisions(request_id),
            execution_key varchar(36) NOT NULL UNIQUE REFERENCES execution_jobs(execution_key),
            reference varchar(32) NOT NULL UNIQUE,
            revision integer NOT NULL,
            created_at timestamptz NOT NULL,
            FOREIGN KEY (request_id, revision) REFERENCES exception_revisions(request_id, revision)
        )
    """)
    op.execute("ALTER TABLE audit_events ADD COLUMN request_id varchar(36)")
    op.execute("ALTER TABLE audit_events ADD COLUMN revision integer")
    op.execute("ALTER TABLE audit_events ADD COLUMN source varchar(20)")
    op.execute("CREATE INDEX ix_audit_request ON audit_events (request_id, id)")


def downgrade():
    op.execute("DROP INDEX ix_audit_request")
    for column in ("source", "revision", "request_id"):
        op.drop_column("audit_events", column)
    for table in ("tickets", "execution_jobs", "approval_decisions", "exception_revisions", "exception_requests"):
        op.drop_table(table)
