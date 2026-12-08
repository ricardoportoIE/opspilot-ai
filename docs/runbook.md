# Local demo runbook

## Start and seed

Start Docker and open a terminal at the repository root. On your first run, copy `.env.example` to `.env` with `cp .env.example .env` in Bash or `Copy-Item .env.example .env` in PowerShell. Then run the following commands.

```bash
docker compose up --build -d --wait
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). Use [`/health`](http://127.0.0.1:8017/health) to check that the API process is running and [`/ready`](http://127.0.0.1:8017/ready) to check that the database is at the expected Alembic revision.

## Walk through an exception

All demo accounts use the password `opspilot-demo`. The accounts, hotel properties and reservations are synthetic.

1. Sign in as `staff.york`. Enter `DEMO-EXCEPTION`, open the **Supervisor review** citation and check the booked policy version.
2. Sign in as `staff.bath` in a separate browser profile or private window. The workspace reports that the same reservation is unavailable to this account.
3. Use the York staff session to create an exception draft. Enter a reason and select a simulated resolution if applicable. Review the draft, then select **Submit for approval**.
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

For flexible rates, set the refund notice in hours and use the same number in the decision clauses. Select **Simulate** on a draft to compare how the draft and the current policy would assess the same synthetic reservation. The preview indicates whether each outcome has a supporting clause. **Publish successor** can close the preceding open window at a future start date if all reservations linked to that version still fall within its window.

## Inspect a failure

Use the request history, the `X-Correlation-ID` response header and `docker compose logs api worker` to trace an enquiry or ticket. Set `OPSPILOT_TRACE_STDERR=true` in `.env` and recreate the services to inspect OpenTelemetry spans. The structured logs exclude question text and credentials.

The worker allows up to three attempts for transient failures and recovers interrupted work when the lease expires. For an invalidated request marked **Needs review**, start a fresh enquiry and obtain a new supervisor decision.

## Stop, reset or roll back

Run `docker compose down` to stop the services and retain the demo data volume.

To replace the synthetic dataset, run the reset command while the services are running. The reset requires `OPSPILOT_DEMO=true` and the `opspilot_demo` database. It clears workflow records, audit history and sessions. Sign in again after the reset.

```bash
docker compose exec -T api python -m opspilot.demo reset
```

To roll back locally, back up PostgreSQL first. While the current API container is running, use `docker compose exec -T api alembic downgrade REVISION` with the schema revision required by the earlier commit. Check out that commit and rebuild the services. Downgrades can remove tables, columns and their data. Restore from the backup if that data is needed again.

## Use a different model provider

The walkthrough uses the simulated provider from `.env.example`. For an OpenAI trial, set `OPSPILOT_PROVIDER=openai` and `OPENAI_API_KEY` in `.env`. Seed a fresh demo database for that provider so the published policies use its embeddings. The chat and embedding models can be configured separately. The [published results](evaluation.md) cover the simulated provider.

## Simulate a resolution

An exception draft can carry a simulated full or partial refund, travel credit or reschedule. Full refunds use the verified booking total. Monetary options require a known booking price and currency. Request revisions retain the proposal that was reviewed, and OpsPilot checks it again before recording the outcome in a synthetic ticket.

## Review operations metrics

Supervisors can open the **Operations dashboard** and filter by an assigned property and a decision period of 7 or 30 days. Open and overdue counts describe the current manual case backlog. A case becomes overdue 24 hours after opening, including time spent waiting for information. The average time to first decision uses manual case resolutions and supervisor approvals or rejections recorded in the selected period. It measures elapsed time from case opening or exception request creation.

## Synchronise a reservation with the PMS

In the local demo, sign in as `supervisor.york`, check `DEMO-PMS` and select **Refresh from PMS**. The simulated connection returns an earlier arrival date. The new enquiry shows the outcome against the booked policy and the time of the successful refresh.

To connect an OPERA Cloud sandbox, configure the Oracle Hospitality Integration Platform (OHIP) settings in your local `.env` file.

| Setting | Value |
|---|---|
| `OPSPILOT_PMS_PROVIDER` | `opera_cloud` |
| `OPSPILOT_OHIP_BASE_URL` | HTTPS origin of the OHIP gateway |
| `OPSPILOT_OHIP_APP_KEY` | Sandbox application key |
| `OPSPILOT_OHIP_ACCESS_TOKEN` | Current sandbox access token |
| `OPSPILOT_OHIP_HOTELS` | JSON mapping from local property codes to OHIP hotel IDs and from existing local reservation references to OHIP reservation IDs. Use one OHIP hotel per property. |

Use the example in `.env.example` for the mapping format. Apply the settings with `docker compose up -d --force-recreate api`. Repeat that command when the access token changes. [Example environment](../.env.example) · [Oracle reservation API specification](https://github.com/oracle/hospitality-api-docs/blob/main/rest-api-specs/property/v1/rsv.json)

The connector reads the current reservation status and arrival date. If the date changes, OpsPilot combines the new date with the existing check-in time in the property's time zone. The local records supply the rate, price, policy version and refund status. If a refresh fails, the workspace shows the previous snapshot and its last synchronisation time, if available. The automated tests use simulated OHIP responses. A configured sandbox is required to verify the hotel's permissions and data.

## Record the product demo

Start with a freshly seeded synthetic demo and keep the simulated model and PMS providers enabled. Use Node.js 24 and run the following commands while Compose is running. The recorder completes the workflows before updating the WebM video and dashboard preview in `docs/`.

```bash
cd frontend
npm ci
npx playwright install chromium
npm run record-demo
```

For a separate Compose project, set `OPSPILOT_BASE_URL` to its web address and `OPSPILOT_DEMO_COMPOSE_PROJECT` to its project name so the ticket replay runs against the same demo.

## Monitor AI assessments

The Operations dashboard shows assessment duration, model attempts, manual fallbacks and reported chat token usage within each assigned property. Estimated chat cost uses the configured input and output prices when the provider reports usage. Set `OPSPILOT_DAILY_AI_ENQUIRY_LIMIT` to cap assessment attempts per property and UTC day. The default of 0 allows all attempts. If capacity is exhausted or an assessment provider is unavailable, the enquiry remains available for manual review.

## Configure corporate sign-in

Register a confidential OpenID Connect client. Its redirect URI must match `OPSPILOT_PUBLIC_ORIGIN` followed by `/api/v1/sso/callback`. Use the issuer's authorisation, token and JWKS URLs and configure `client_secret_basic`, RS256 and the S256 proof key flow. Set the `OPSPILOT_OIDC_*` environment values from the example configuration. [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html) · [Example settings](../.env.example)

```bash
docker compose exec -T api python -m opspilot.provision --organisation ACME --organisation-name 'Acme Hotels' --property ACME-YORK --property-name 'Acme York' --username supervisor.acme --subject SUBJECT_FROM_IDP --role supervisor
```

Provisioning binds the issuer and exact subject to a local account. Choose unique organisation, property and reservation codes. Operational roles require property assignments, and policy administrators manage policies for their own organisation. Deactivate the local account to revoke its OpsPilot sessions. The project validates the sign-in flow using a simulated identity provider.

## Secure the workspace

For a corporate deployment, set `OPSPILOT_DEMO=false`, replace the sample database credentials and set `OPSPILOT_PUBLIC_ORIGIN` to the exact HTTPS origin users open, such as `https://workspace.example.test`. Serve the web container through a TLS-terminating ingress on that origin and keep the API, worker and database on private networks. The Compose demo binds the workspace and API to loopback. Demo mode defaults to `http://127.0.0.1` with `OPSPILOT_WEB_PORT`, and enables the synthetic password sign-in and interactive API documentation. [Example settings](../.env.example)

The browser uses an `HttpOnly`, `SameSite=Strict` session cookie, with `Secure` and the `__Host-` prefix on HTTPS. Cookie-authenticated changes and browser sign-in require the configured origin. The web server applies a same-origin content security policy, and the API limits request bodies and concurrent policy document extraction. Password sign-in limits attempts per account and by the network peer the API can verify. Connections through the same reverse proxy can share that peer budget. Apply per-client rate limits at the ingress for a public deployment.

CI checks locked application dependencies for published advisories and exercises browser sessions and database-backed authorisation. Validate the real identity provider, ingress, TLS and live service configuration when preparing a deployment.

## Import a policy document

Select the property, rate plan and notice window before choosing a PDF or DOCX file of up to 2 MiB. Use **Extract document text** to preview the extracted passages. The importer supports selectable PDF text and Word paragraphs. Review the Markdown and save a draft. **Compare sections** shows changes against the currently effective policy. Run **Simulate** before publication. A published citation shows the source page or paragraph when the passage still matches the extracted text.

## Prepare a guest reply

Open a manual case and select **Generate guest reply**. The copilot shows the case summary, the verified reservation status and check-in, any facts to confirm, and an editable British English template. The configured model receives the case status and review category to select a tone. The local template supplies the message wording, including when the model is unavailable. Save a revision after editing. A different supervisor can approve that revision for copying. A change to the case or reservation requires a fresh draft and approval.
