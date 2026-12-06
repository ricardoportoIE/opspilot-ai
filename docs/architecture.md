# Architecture decisions

```mermaid
flowchart LR
    Browser[Staff and supervisor workspace] --> API[FastAPI]
    API --> Read[MCP reservation read]
    API --> Evidence[Authorised policy retrieval]
    Evidence --> Model[Structured model assessment]
    API --> PG[(PostgreSQL and pgvector)]
    Read --> PG
    Evidence --> PG
    Worker[Execution worker] --> Write[Executor-only MCP tool]
    Worker --> PG
    Write --> PG
```

## Booked policy evidence

The reservation pins the version that applied at confirmation. PostgreSQL rejects overlapping published windows within a property and rate plan. Publishing activates all validated chunks atomically and freezes the published version. Both retrieval and citation reads apply the caller's property and visibility rules. An evidence assessment can withhold an answer. Eligibility and the displayed explanation come from the server's verified rules.

## Supervisor review

The read tool's process identity comes from the authenticated application session. Its request schema holds the reservation reference only. The supervisor decides a frozen revision with a recorded reason. A separate executor process exposes the write tool and accepts the ID, revision and execution key from a durable job. It derives ticket content from stored records and checks live roles, memberships, reservation data and policy applicability.

## Ticket recovery

The approval and job share a transaction. The worker claims a due job with a lease. PostgreSQL enforces one active request per reservation and one ticket per approved request. The executor serialises writes by locking the request. The worker checks for an existing ticket by execution key when a response is lost or a lease expires. A retry or authorised replay returns the same committed reference.

## Release scope

The demo uses loopback-bound Compose services, synthetic credentials and a local stdio transport. The local fake model exercises policy retrieval, access control and the ticket workflow without a provider account. Published quality results cover synthetic enquiries. Live model quality, cloud deployment, production identity, traffic capacity and multi-tenancy are outside the verified release scope.
