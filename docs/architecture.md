# Architecture decisions

OpsPilot AI separates policy retrieval, supervisor decisions and ticket execution. The web application reads the evidence and submits requests. A worker executes recorded approvals through a separate MCP tool.

```mermaid
flowchart LR
    Browser[Staff and supervisor workspace] --> API[FastAPI]
    API --> Read[MCP reservation read]
    API --> PMS[Read-only PMS connector]
    API --> Evidence[Authorised policy retrieval]
    Evidence --> Model[Structured model assessment]
    API --> PG[(PostgreSQL and pgvector)]
    Read --> PG
    Evidence --> PG
    Worker[Execution worker] --> Write[Executor-only MCP tool]
    Worker --> PG
    Write --> PG
```

## Preserve the policy that applied at booking

The reservation stores the policy version that applied at confirmation. That version keeps its rules and evidence for older bookings after later publications. PostgreSQL rejects overlapping publication windows for a property and rate plan. Publication activates all validated passages in one transaction. A scheduled successor can close an open window only after the existing version began, before any bookings would be affected, and while the boundary is still in the future. [Policy publication and retrieval](../backend/opspilot/policies.py)

The hybrid search combines PostgreSQL full-text ranking with pgvector cosine ranking. It limits candidates to the caller's property, rate, visibility and booked version. The model assesses which passages support the outcome, and the server applies the eligibility rules and validates the citations. Missing or unusable evidence leads to manual review. [Enquiry pipeline](../backend/opspilot/enquiries.py) · [Measured retrieval results](evaluation.md)

## Require a recorded decision before execution

The API starts a local MCP subprocess for a reservation lookup. It supplies the caller's identity from the authenticated session. The read tool accepts a reservation reference and checks the caller's role and property membership. The transport uses standard input and output. [MCP tool definitions](../backend/opspilot/mcp_server.py) · [MCP Python SDK transport documentation](https://py.sdk.modelcontextprotocol.io/client/transports/#stdio)

Submission freezes the request revision. Drafts and pending requests expire after 48 hours, and an approval expires after 24 hours. An authorised supervisor records the decision and reason for that revision. The executor receives the request identifier, revision and execution key from the job. It derives the ticket from stored records and rechecks roles, property membership, expiry, reservation state and policy applicability. [Approval workflow](../backend/opspilot/approval_api.py) · [Executor checks](../backend/opspilot/execution.py)

## Recover work without duplicating tickets

The recorded approval and execution job share a transaction. The worker temporarily claims each due job with a lease. PostgreSQL enforces one active request per reservation and one ticket per approved request. The executor serialises writes by locking the request. If a response is lost or a lease expires, the worker checks the execution key for an existing ticket before trying again. An authorised replay returns the original reference. [Job recovery](../backend/opspilot/worker.py) · [Approval and replay tests](../backend/tests/test_approvals.py)

## Refresh the reservation snapshot

The PMS refresh checks property membership before calling the external service and again before committing the new snapshot. The reservation revision changes when its status or check-in changes. A separate synchronisation sequence guards against an older response replacing a later refresh. The booked policy remains anchored to confirmation. [PMS synchronisation](../backend/opspilot/pms_api.py) · [Provider contract tests](../backend/tests/test_pms.py)

## Verified scope

The demo runs locally with loopback-bound Compose services, synthetic credentials and a simulated model provider. The published evaluation measures synthetic enquiries. Production identity, live model quality, cloud deployment, traffic capacity and multi-tenancy remain outside the scope of validation. [Evaluation methodology](evaluation.md#method)
