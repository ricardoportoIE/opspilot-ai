# OpsPilot AI

OpsPilot AI helps front-desk colleagues at a fictional UK hotel group answer refund enquiries. It cites the policy version that applied when the reservation was made and lets staff send an exception to a supervisor. A valid approval can produce a single synthetic ticket with an audit history.

The project combines retrieval-augmented generation (RAG) with Model Context Protocol (MCP) tools for reservation lookups and approved ticket creation. The workspace uses React and TypeScript. FastAPI, PostgreSQL and pgvector handle the workflow and policy retrieval.

[Watch the 28-second demo](docs/opspilot-demo.webm) · [Follow the walkthrough](docs/runbook.md#walk-through-an-exception) · [Read the evaluation](docs/evaluation.md)

![OpsPilot AI supervisor workspace showing a synthetic ticket and its audit history](docs/workspace.png)

## Run locally

Start Docker with Compose. From the repository root, copy `.env.example` to `.env` with `cp .env.example .env` in Bash or `Copy-Item .env.example .env` in PowerShell. The default configuration uses synthetic data and a simulated model provider.

```bash
docker compose up --build -d --wait
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). Sign in as `staff.york` with the demo password `opspilot-demo`. The seed command lists the other accounts and reservation references. Use [the runbook](docs/runbook.md) for the full staff and supervisor walkthrough, replay and reset.

| Try this | Expected result |
|---|---|
| Compare `DEMO-FLEX` and `DEMO-NEW` as `staff.york` | Each eligible enquiry cites the policy version that applied at booking. |
| Look up `DEMO-FLEX` as `staff.bath` | The lookup returns a generic unavailable message. |
| Look up `DEMO-LEGACY` | The decision explains the missing booked policy and offers a referral to the case centre. |
| Submit a simulated partial refund for `DEMO-EXCEPTION` and approve it as `supervisor.york` | The supervisor sees the frozen amount. The worker creates a synthetic ticket, and a replay returns the same reference. |
| Simulate a draft policy as `policy.admin` | Compare the existing and draft notice windows before publication. |
| Open the Operations dashboard as `supervisor.york` | See open and overdue cases and decision times for assigned properties. |
| Check and refresh `DEMO-PMS` as `supervisor.york` | An earlier arrival changes the decision. The result shows when the simulated PMS was last synchronised. |

## Evaluation results

On 6 December 2026, both retrieval modes ran against the same 40 labelled synthetic enquiries using the simulated provider.

| Measure | Full-text search | Hybrid search |
|---|---:|---:|
| Enquiries matching the expected outcome | 32/40 | 40/40 |
| Labelled enquiries with evidence retrieved in the top five | 10/18 | 18/18 |
| Correct decisions to abstain | 15/15 | 15/15 |
| Observed scope violations | 0 | 0 |

The [evaluation report](docs/evaluation.md) defines the measures, lists individual misses and reports the ten holdout cases separately. The coverage is limited to the synthetic enquiry set. Live model quality and production performance remain unmeasured.

## Review the implementation

- **Policy evidence.** The reservation keeps the booked version. Retrieval and citation requests enforce property access and policy visibility. [Policy retrieval and publication](backend/opspilot/policies.py)
- **Supervisor approval.** Submission freezes the request revision. An authorised supervisor records the decision, and the executor rechecks access, expiry and the reservation before writing a ticket. [Approval API](backend/opspilot/approval_api.py) · [Ticket executor](backend/opspilot/execution.py)
- **Retry and replay.** PostgreSQL enforces one ticket per approved request. The integration tests exercise concurrent execution and worker recovery with the same execution key. [Worker](backend/opspilot/worker.py) · [PostgreSQL integration tests](backend/tests/test_approvals.py)
- **PMS synchronisation.** The OPERA Cloud connector reads reservation status and arrival from a configured OHIP sandbox. Tests cover property isolation, malformed provider responses and concurrent refreshes. [Connector](backend/opspilot/pms.py) · [Configuration](docs/runbook.md#synchronise-a-reservation-with-the-pms)

The [architecture notes](docs/architecture.md) describe the service boundaries and explain the design decisions. The local API also exposes [interactive API documentation](http://127.0.0.1:8017/docs).

## Reproduce the checks

Run the PostgreSQL suite and evaluation from the repository root after migration and seeding. Adjust the test connection URL if you change the demo database password.

```bash
docker compose exec -T api alembic check
docker compose exec -T -e TEST_DATABASE_URL=postgresql+psycopg://opspilot:opspilot-local@db/opspilot_demo api pytest
docker compose exec -T api python -m opspilot.evals run --provider=fake --assert-safety
```

For browser tests, use Node.js 24 and start with fresh synthetic demo data. The tests create workflow records and refresh the simulated PMS. The [runbook](docs/runbook.md) explains how to reset the demo when you can discard its history. Run the following commands while Compose is running.

```bash
cd frontend
npm ci
npm run build
npx playwright install chromium
npm test
```

The [GitHub Actions workflow](.github/workflows/ci.yml) runs the schema check, PostgreSQL suite, production build, Chromium tests and labelled evaluation. It uploads the per-enquiry evaluation results as a build artefact.
