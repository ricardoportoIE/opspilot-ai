# OpsPilot AI

OpsPilot AI gives front-desk colleagues at a fictional UK hotel group a consistent way to handle reservation refund enquiries.

[Watch the short demo](docs/opspilot-demo.webm) or [follow the local runbook](docs/runbook.md).

![OpsPilot AI workspace showing a synthetic ticket and request history](docs/workspace.png)

## Run locally

Use Docker with Compose. Copy `.env.example` to `.env` and run the following from the repository root.

```bash
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m opspilot.demo seed
```

Open [the workspace](http://127.0.0.1:5177). Sign in as `staff.york` with `opspilot-demo` and enter `DEMO-FLEX`, `DEMO-EXCEPTION` or `DEMO-REFUNDED`. All accounts and reservations are synthetic.

Sign in as `staff.bath` and enter `DEMO-FLEX` to verify that the reservation is unavailable. The seed command lists the supervisor and policy administration accounts.

## Verification

```bash
docker compose exec api pytest
docker compose exec -e TEST_DATABASE_URL=postgresql+psycopg://opspilot:opspilot-local@db/opspilot_demo api pytest
cd frontend
npm ci
npx playwright install chromium
npm test
```

Adjust the PostgreSQL test URL if you changed the local demo password. The [local API](http://127.0.0.1:8017) exposes `/health` for liveness and `/ready` for migration readiness.

## Policy evidence

Open the citation under the eligibility decision to inspect the exact passage and booked version. Compare `DEMO-FLEX` (superseded version) with `DEMO-NEW` (current version). `DEMO-LEGACY` requires manual review. `DEMO-RESTRICTED` produces citations only for an assigned supervisor.

The policy administrator can create Markdown drafts and publish complete versions. Use headings such as `## Supervisor review [exception-review]`. A decision clause must match the supported wording for the rate plan. Examples are available in [the demo policies](backend/opspilot/demo_policies.py) and [the clause definitions](backend/opspilot/policies.py). Effective windows use inclusive starts and exclusive ends.

Retrieval scopes candidates by property, rate, visibility and the booked version before ranking. PostgreSQL full-text and pgvector cosine rankings are combined. The fake provider is the default. To use OpenAI, configure the separate chat and embedding models in `.env` and seed a fresh demo database for that provider. The embedding index uses 128 dimensions and tracks its model. Published policy text and chunks are immutable. If the evidence or provider fails, the workflow returns manual review.

The [official MCP Python SDK](https://py.sdk.modelcontextprotocol.io/client/transports/) runs a local stdio subprocess for each enquiry. The API supplies the signed-in user from its trusted session. The tool accepts only a reservation reference and checks the user's live role and membership again. A timeout returns manual review without persisting an actionable enquiry.

## Supervisor review

1. As `staff.york`, look up `DEMO-EXCEPTION`, open the evidence, enter a reason and create a draft. Submit the revision for approval.
2. In a separate browser session, sign in as `supervisor.york`. Open the request from the approval queue, inspect the frozen reason and policy, then record a decision with a reason.
3. Return to the request and verify its ticket reference and history. The local worker claims the approved job, rechecks live access and reservation details, and runs the executor-only MCP tool.

Drafts and pending requests expire after 48 hours. An approval expires after 24 hours. Tickets use a database-enforced request key. Recovery after a lost response checks for the original ticket before another attempt. The demo creates synthetic tickets.

## Evaluation and diagnostics

```bash
docker compose exec api python -m opspilot.evals run --provider=fake
```

The [recorded evaluation](docs/evaluation.md) compares full-text and hybrid retrieval against 40 labelled synthetic enquiries. Add `--format=json` for per-case results or `--assert-safety` to enforce the scope, tool and abstention checks during a run. The [holdout cases](backend/opspilot/evaldata/holdout-v1.jsonl) have their own results.

The API and worker write structured logs with correlation and trace identifiers. Set `OPSPILOT_TRACE_STDERR=true` to inspect OpenTelemetry spans for the request, model, retrieval, MCP and execution steps. Use the `X-Correlation-ID` header or the authorised request history to follow a case. Request and model content are excluded from the structured logs.

The [architecture decisions](docs/architecture.md) explain versioned retrieval, the approval boundary and idempotent execution. The release was verified locally using Docker Compose. Cloud deployment and live model quality were not measured.
