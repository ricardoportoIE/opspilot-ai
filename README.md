# OpsPilot AI

OpsPilot AI is a portfolio project for a fictional UK hotel group. Front-desk staff check refund eligibility against the policy in force at booking, see the evidence behind the decision and refer uncertain cases for manual review. Supervisors review exception requests, and an approved request can create a single synthetic ticket with an audit history.

The project combines retrieval-augmented generation (RAG) with Model Context Protocol (MCP) tools for reservation lookups and approved ticket creation. The workspace uses React and TypeScript. FastAPI, PostgreSQL and pgvector handle the workflow and policy retrieval.

[Watch the product demo](docs/opspilot-demo.webm) · [Follow the walkthrough](docs/runbook.md#walk-through-an-exception) · [Read the evaluation](docs/evaluation.md)

The video shows how staff check refund eligibility, refer a case for manual review and submit a simulated resolution for approval. It also covers the operations dashboard, simulated PMS synchronisation and policy preview.

![OpsPilot AI operations dashboard for the York property, showing one open manual case and one recorded decision](docs/workspace.png)

## Run locally

Start Docker and open a terminal at the repository root. On your first run, copy `.env.example` to `.env` with `cp .env.example .env` in Bash or `Copy-Item .env.example .env` in PowerShell. The default configuration uses synthetic data, a simulated model provider and a simulated property management system (PMS).

```bash
docker compose up --build -d --wait
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). Sign in as `staff.york` with the demo password `opspilot-demo`. The seed command lists the other accounts and reservation references. Use [the runbook](docs/runbook.md) for the full staff and supervisor walkthrough, replay and reset.

| Demo scenario | Expected result |
|---|---|
| Compare `DEMO-FLEX` and `DEMO-NEW` as `staff.york` | Each eligible enquiry cites the policy version that applied at booking. |
| Look up `DEMO-FLEX` as `staff.bath` | The workspace reports that the reservation is unavailable to this account. |
| Look up `DEMO-LEGACY` as `staff.york` | The workspace explains why it cannot verify the policy in force at booking and offers a referral to the case centre. |
| Submit a simulated partial refund for `DEMO-EXCEPTION` as `staff.york`, then approve it as `supervisor.york` | The supervisor sees the amount from the submitted revision. The worker creates a synthetic ticket, and a replay returns the same reference. |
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

The evaluation covers synthetic enquiries with a simulated provider. See the report for the scoring criteria, individual results and the ten holdout cases. [Evaluation report](docs/evaluation.md)

## Review the implementation

- **Policy evidence.** The reservation keeps the booked version. Retrieval and citation requests enforce property access and policy visibility. [Policy retrieval and publication](backend/opspilot/policies.py)
- **Supervisor approval.** Submission freezes the request revision. An authorised supervisor records the decision, and the executor rechecks access, expiry and the reservation before writing a ticket. [Approval API](backend/opspilot/approval_api.py) · [Ticket executor](backend/opspilot/execution.py)
- **Retry and replay.** PostgreSQL enforces one ticket per approved request. The integration tests exercise concurrent execution and worker recovery with the same execution key. [Worker](backend/opspilot/worker.py) · [PostgreSQL integration tests](backend/tests/test_approvals.py)
- **PMS synchronisation.** The read-only OPERA Cloud connector uses the Oracle Hospitality Integration Platform (OHIP) to retrieve reservation status and arrival dates. Tests use simulated OHIP responses to check property access, malformed responses and concurrent refreshes. A live sandbox requires hotel credentials. [Connector](backend/opspilot/pms.py) · [Configuration](docs/runbook.md#synchronise-a-reservation-with-the-pms)
- **Enterprise workflows.** Corporate sign-in uses OpenID Connect and organisation-scoped access. Supervisors can inspect assessment provenance and report model usage. Policy administrators can import PDF and DOCX drafts with source citations, and the case copilot prepares guest replies for human approval. [Corporate sign-in](docs/runbook.md#configure-corporate-sign-in) · [Policy imports](docs/runbook.md#import-a-policy-document) · [Case replies](docs/runbook.md#prepare-a-guest-reply)

The [architecture notes](docs/architecture.md) describe the service boundaries and explain the design decisions. The local API also exposes [interactive API documentation](http://127.0.0.1:8017/docs).

## Reproduce the checks

Run the PostgreSQL suite and evaluation from the repository root after migration and seeding. Adjust the test connection URL if you change the demo database password.

```bash
docker compose exec -T api alembic check
docker compose exec -T -e TEST_DATABASE_URL=postgresql+psycopg://opspilot:opspilot-local@db/opspilot_demo api pytest
docker compose exec -T api python -m opspilot.evals run --provider=fake --assert-safety
```

For browser tests, use Node.js 24 and start with a fresh synthetic dataset. The tests create workflow records and refresh the simulated PMS. Run the following commands while Compose is running. [Reset instructions](docs/runbook.md#stop-reset-or-roll-back)

```bash
cd frontend
npm ci
npm run build
npx playwright install chromium
npm test
```

The [GitHub Actions workflow](.github/workflows/ci.yml) runs the schema check, PostgreSQL suite, production build, Chromium tests and labelled evaluation. It uploads the per-enquiry evaluation results as a build artefact.
