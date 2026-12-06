# Local demo runbook

## Start and seed

Copy `.env.example` to `.env`. Run these commands from the repository root.

```bash
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). The [API liveness endpoint](http://127.0.0.1:8017/health) checks that the process is running. The [readiness endpoint](http://127.0.0.1:8017/ready) checks the database schema.

## Walk through an exception

1. Sign in as `staff.york` with `opspilot-demo`. Enter `DEMO-EXCEPTION`, open the **Supervisor review** citation and check the booked policy version.
2. Sign in as `staff.bath` in a separate session. The same reference returns a generic unavailable message.
3. Use the York staff session to create an exception draft and submit it. Review the revision shown in the request summary.
4. Sign in as `supervisor.york` in a separate session. Filter the queue to York, open the pending request, review its reason and evidence, then record approval with a reason.
5. Watch for **Ticket created**. Copy the request ID shown with the request details.
6. Replay the completed request using the command below. Refresh the request status to inspect the replay event and check that the reference matches.

```bash
docker compose exec api python -m opspilot.demo replay --request-id REQUEST_ID
```

The seed command lists more reservation references and the policy administration account. Use `DEMO-LEGACY` for manual review and compare `DEMO-FLEX` with `DEMO-NEW` to see the older and newer policy versions.

## Recover or stop

Use the request history, the response correlation header and `docker compose logs api worker` to locate a failure. The worker retries transient errors up to three attempts and recovers interrupted work when its lease expires. Use a fresh enquiry and supervisor decision if an invalidated request reaches **Needs review**.

To roll back locally with data preservation, take a PostgreSQL backup, use the previous reviewed commit, apply the matching Alembic downgrade where the migration supports it, then rebuild the services. Downgrading removes tables or columns introduced by the reverted milestones. Restore the backup if that history is needed.

Stop the services with `docker compose down`. The demo data volume is kept. To reseed the workspace, run the following command and sign in again. It replaces the existing demo data, including audit history and sessions, and requires the demo flag and dedicated database name.

```bash
docker compose exec api python -m opspilot.demo reset
```
