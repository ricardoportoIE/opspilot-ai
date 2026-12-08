# OpsPilot AI

OpsPilot AI is an AI-assisted workspace for reservation refunds and policy exceptions at a fictional UK hotel group. It shows staff which booking facts and policy passages support an assessment and routes uncertain cases to a supervisor.

[Watch the product demo](docs/opspilot-demo.webm) · [Follow the walkthrough](docs/runbook.md#walk-through-an-exception) · [Read the evaluation](docs/evaluation.md)

![OpsPilot AI operations dashboard for the York property, showing one open manual case and one recorded decision](docs/workspace.png)

## Features

- **Refund eligibility.** Checks a reservation against the policy version in force at booking, cites supporting passages and refers cases with insufficient evidence for manual review.
- **Case centre and exception approvals.** Staff can refer cases, follow their status and propose a simulated full or partial refund, travel credit or reschedule. Supervisors can take ownership, request information or decide on a submitted revision. An approved exception produces a single synthetic ticket, even if execution is retried.
- **Guest reply copilot.** Shows the reservation facts and outstanding checks alongside an editable British English template. The model selects a tone, and a different supervisor approves the saved reply before it can be copied.
- **Versioned policy management.** Administrators can draft policies in Markdown or import selectable PDF text and Word paragraphs, compare sections, simulate decisions and publish a new version. Citations show the original page or paragraph when the text still matches the source.
- **Operations and AI oversight.** Supervisors can view case backlogs, overdue work and decision times by property, inspect assessment evidence and model usage, and track estimated costs when the provider reports token usage and prices are configured. Daily limits route excess enquiries to manual review.
- **Reservation synchronisation.** The read-only OPERA Cloud connector retrieves reservation status and arrival dates through OHIP. The local demo uses a simulator. [PMS configuration](docs/runbook.md#synchronise-a-reservation-with-the-pms)
- **Corporate access and audit.** OpenID Connect links provisioned users to organisations and roles. The API enforces property access, and audit history records assessment, approval and execution activity. Browser session and deployment controls are described in the runbook. [Security and deployment](docs/runbook.md#secure-the-workspace)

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

The React and TypeScript workspace calls a FastAPI backend. Policy retrieval combines PostgreSQL full-text search and pgvector similarity search. Model Context Protocol (MCP) tools separate reservation reads from approved ticket writes. [Architecture notes](docs/architecture.md) · [Interactive API documentation for the local demo](http://127.0.0.1:8017/docs)

## Reproduce the checks

Run the PostgreSQL suite and evaluation from the repository root after migration and seeding. Adjust the test connection URL if you change the demo database password.

```bash
docker compose exec -T api alembic check
docker compose exec -T -e TEST_DATABASE_URL=postgresql+psycopg://opspilot:opspilot-local@db/opspilot_demo api pytest
docker compose exec -T api python -m opspilot.evals run --provider=fake --suite=v2 --compare-prompt=refund-evidence-v2 --assert-safety --assert-quality
```

For browser tests, use Node.js 24 and start with a fresh synthetic dataset. The tests create workflow records and refresh the simulated PMS. Run the following commands while Compose is running. [Reset instructions](docs/runbook.md#stop-reset-or-roll-back)

```bash
cd frontend
npm ci
npm run build
npx playwright install chromium
npm test
```

GitHub Actions runs the schema check, PostgreSQL and Chromium tests, production build, dependency audits and a 44-case labelled evaluation. It uploads the per-enquiry evaluation results as a build artefact. [CI workflow](.github/workflows/ci.yml)
