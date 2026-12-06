# Local demo runbook

## Start and seed

Start Docker with Compose. Copy `.env.example` to `.env` using `cp .env.example .env` in Bash or `Copy-Item .env.example .env` in PowerShell. Run the following from the repository root.

```bash
docker compose up --build -d --wait
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). Use [`/health`](http://127.0.0.1:8017/health) to check that the API process is running and [`/ready`](http://127.0.0.1:8017/ready) to check that the database is at the expected Alembic revision.

## Walk through an exception

All demo accounts use the password `opspilot-demo`. The accounts, hotel properties and reservations are synthetic.

1. Sign in as `staff.york`. Enter `DEMO-EXCEPTION`, open the **Supervisor review** citation and check the booked policy version.
2. Sign in as `staff.bath` in a separate session. The same reference returns a generic unavailable message.
3. Use the York staff session to create an exception draft and submit it. Review the revision shown in the request summary.
4. Sign in as `supervisor.york` in a separate session. Set the **Property** filter to **YORK**, open the pending request, review its reason and evidence, then approve it and record a reason.
5. Watch for **Ticket created**. Copy the request ID shown with the request details.
6. Replace `REQUEST_ID` in the following command and run it. Select **Refresh status** and open **Request history** to see the replay event. The ticket reference should match the first execution.

```bash
docker compose exec -T api python -m opspilot.demo replay --request-id REQUEST_ID
```

Use `DEMO-LEGACY` for a manual-review result. Compare `DEMO-FLEX` with `DEMO-NEW` to see the older and newer policy versions. The policy administration account is listed by the seed command.

The **Decision details** panel shows the reservation facts used at enquiry time, the reason for the result, and the notice threshold when the booked policy supports it.

## Follow a manual review through to resolution

1. As `staff.york`, look up `DEMO-LEGACY` and select **Send to manual review**. Repeating the referral returns the existing open case.
2. As `supervisor.york`, open **Case centre**, select the case and use **Take case**. Request information from the requester or record a resolution with a note.
3. Use **Refresh case** in the staff session to see the assigned supervisor, current status and recorded updates.

## Publish a policy draft

Use the policy administration workspace to create a Markdown draft. A heading such as `## Supervisor review [exception-review]` identifies a passage. The publishing checks require decision clauses to match the supported wording for the rate plan. A publication window includes its start and excludes its end. [Demo policy templates](../backend/opspilot/demo_policies.py) · [Publication rules](../backend/opspilot/policies.py)

For flexible rates, set the refund notice in hours and use the same number in the decision clauses. Open **Simulate** on a draft to compare a synthetic reservation against the currently effective policy. The preview flags unavailable decision clauses. **Publish successor** can close the preceding open window at a future start date when all existing bookings still fall inside the preceding window.

## Inspect a failure

Use the request history, the `X-Correlation-ID` response header and `docker compose logs api worker` to trace an enquiry or ticket. Set `OPSPILOT_TRACE_STDERR=true` in `.env` and recreate the services to inspect OpenTelemetry spans. The structured logs exclude question text and credentials.

The worker allows up to three attempts for transient failures and recovers interrupted work when the lease expires. For an invalidated request marked **Needs review**, start a fresh enquiry and obtain a new supervisor decision.

## Stop, reset or roll back

Stop the services with `docker compose down`. The demo data volume is kept. To reseed the workspace, run the following command and sign in again. It replaces the existing demo data, including audit history and sessions, and requires the demo flag and dedicated database name.

```bash
docker compose exec -T api python -m opspilot.demo reset
```

Before a local rollback, back up PostgreSQL. Apply the Alembic downgrade to the revision required by the previous reviewed commit, then check out that commit and rebuild the services. A downgrade can remove tables or columns added since the target revision. Use the backup to recover data removed by the downgrade.

## Use a different model provider

The walkthrough uses the simulated provider from `.env.example`. For an OpenAI trial, set `OPSPILOT_PROVIDER=openai` and `OPENAI_API_KEY` in `.env`. Seed a fresh demo database for that provider so the published policies use its embeddings. The chat and embedding models can be configured separately. The [published results](evaluation.md) cover the simulated provider.

## Simulate a resolution

An exception draft can carry a simulated full or partial refund, travel credit or reschedule. Full refunds use the verified booking total. Monetary options require a known booking price and currency. Request revisions retain the proposal that was reviewed, and OpsPilot checks it again before recording the outcome in a synthetic ticket.

## Review operations metrics

Supervisors can open the Operations dashboard and filter by an assigned property and a seven-day or thirty-day period. Open and overdue counts are the current manual case backlog. A case becomes overdue at 24 hours, including time spent waiting for information. The mean decision time covers manual case resolutions and supervisor approvals or rejections recorded in the selected period, measured from case opening or exception request creation.

## Synchronise a reservation with the PMS

In the local demo, sign in as `supervisor.york`, check `DEMO-PMS` and select **Refresh from PMS**. The simulated connection returns an earlier arrival date. The new enquiry shows the outcome against the booked policy and the time of the successful refresh.

To use an OPERA Cloud sandbox, set `OPSPILOT_PMS_PROVIDER=opera_cloud`, `OPSPILOT_OHIP_BASE_URL` to the HTTPS OHIP gateway origin, `OPSPILOT_OHIP_APP_KEY` to the sandbox application key and `OPSPILOT_OHIP_ACCESS_TOKEN` to a current access token. Set `OPSPILOT_OHIP_HOTELS` to a JSON object mapping local property codes to hotel IDs and existing local reservation references to OHIP reservation IDs. Use one OHIP hotel per local property and keep credentials in local environment configuration. Recreate the API container when the access token changes. See the [OHIP reservation request](https://www.postman.com/hospitalityapis/oracle-hospitality-apis/request/ypetqqd/retrieve-reservation-details-by-id) and [Oracle's reservation schema](https://github.com/oracle/hospitality-api-docs/blob/main/rest-api-specs/property/v1/rsv.json).

The connector reads the current reservation status and arrival date. For a changed date it uses the reservation's existing local check-in time in the property's configured time zone. OpsPilot uses its local records for the rate, price, booked policy and refunds. After an unsuccessful refresh, the workspace shows the last verified snapshot and its timestamp. Use a configured sandbox to verify tenant-specific permissions and data.
