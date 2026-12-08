# Architecture decisions

OpsPilot AI separates policy retrieval, supervisor decisions and ticket execution. Staff use the web application to review evidence and submit requests. A worker executes recorded approvals through a separate Model Context Protocol (MCP) tool.

```mermaid
flowchart LR
    Browser[Staff and supervisor workspace] --> API[FastAPI]
    API --> Read[MCP reservation read]
    API --> PMS[Read-only PMS connector]
    PMS --> OHIP[OPERA Cloud OHIP gateway]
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

The reservation stores the policy version in force at confirmation. PostgreSQL rejects overlapping publication windows for the same property and rate plan. Publication makes all validated passages available together. A scheduled successor can close an open window at a future boundary if that boundary falls after the preceding window started and all reservations linked to the preceding version still fall within its window. [Policy publication and retrieval](../backend/opspilot/policies.py)

The hybrid search combines PostgreSQL full-text ranking with pgvector cosine ranking. It limits candidates to the caller's property, rate, visibility and booked version. The model assesses which passages support the outcome, and the server applies the eligibility rules and validates the citations. Missing or unusable evidence leads to manual review. [Enquiry pipeline](../backend/opspilot/enquiries.py) · [Measured retrieval results](evaluation.md)

## Require a recorded decision before execution

The API starts a local MCP subprocess for a reservation lookup. It supplies the caller's identity from the authenticated session. The read tool accepts a reservation reference and checks the caller's role and property membership. The transport uses standard input and output. [MCP tool definitions](../backend/opspilot/mcp_server.py) · [MCP Python SDK transport documentation](https://py.sdk.modelcontextprotocol.io/client/transports/#stdio)

Submission freezes the request revision, including any simulated resolution. Drafts and pending requests expire 48 hours after creation. An authorised supervisor records the decision and reason for that revision. Approval opens a 24-hour execution window. The executor receives the request identifier, revision and execution key from the job, then rechecks permissions, expiry, reservation state, policy applicability and any simulated resolution before creating a ticket. [Approval workflow](../backend/opspilot/approval_api.py) · [Executor checks](../backend/opspilot/execution.py)

## Recover work without duplicating tickets

The recorded approval and execution job share a transaction. The worker temporarily claims each due job with a lease. PostgreSQL enforces one active request per reservation and one ticket per approved request. The executor serialises writes by locking the request. If a response is lost or a lease expires, the worker checks the execution key for an existing ticket before trying again. An authorised replay returns the original reference. [Job recovery](../backend/opspilot/worker.py) · [Approval and replay tests](../backend/tests/test_approvals.py)

## Refresh the reservation snapshot

A property management system (PMS) refresh checks the supervisor's property membership before calling the provider and again before committing the new snapshot. OpsPilot increments the reservation revision when its status or check-in time changes. A separate synchronisation counter prevents an older response from overwriting a newer snapshot. Refund eligibility uses the policy in force at confirmation. [PMS synchronisation](../backend/opspilot/pms_api.py) · [Provider contract tests](../backend/tests/test_pms.py)

## Verified scope

The assessment provider receives a validated decision clause and its identifier. The text-search query remains in PostgreSQL, and external embedding requests use canonical policy wording. The audit records model and prompt versions, policy and passage identifiers, and the request correlation ID. Supervisors can view assessments within their assigned properties. [Assessment pipeline](../backend/opspilot/enquiries.py)

The demo runs locally with loopback-bound Compose services, synthetic credentials and a simulated model provider. The published evaluation measures synthetic enquiries. Production identity, live model quality, cloud deployment, traffic capacity and multi-tenancy remain outside the scope of validation. [Evaluation methodology](evaluation.md#method)
