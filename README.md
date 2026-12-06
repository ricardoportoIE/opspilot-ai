# OpsPilot AI

OpsPilot AI gives front-desk colleagues at a fictional UK hotel group a consistent way to handle reservation refund enquiries.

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

Adjust the PostgreSQL test URL if you changed the local demo password. The [local API](http://127.0.0.1:8017) exposes `/health` for liveness and `/ready` for migration readiness. FastAPI verifies live roles and property assignments, and calculates deadlines from UTC check-in timestamps. This milestone provides a fixture-only decision preview.
