import { useEffect, useState, type FormEvent } from 'react'
import { api, message } from './api'
import { ResolutionProposal, proposalDescription, readProposal, type Proposal, type ResolutionOptions } from './ResolutionProposal'

type Summary = {
  id: string
  reference: string
  property_code: string
  revision: number
  expires_at: string
  reason: string
  status: string
  can_decide: boolean
}
type Citation = { version_id: number; section_id: string; heading: string; version: string; chunk_id: number }
type Exception = Summary & {
  ticket_reference: string | null
  approval_reason: string | null
  outcome: string | null
  citations: Citation[]
  history: { event: string; occurred_at: string; revision: number }[]
  proposal: Proposal | null
  proposals: { revision: number; proposal: Proposal | null }[]
  resolution_options?: ResolutionOptions
}
type Enquiry = { enquiry_id: string | null; permitted_next_steps: string[]; resolution_options?: ResolutionOptions | null }

const statuses: Record<string, string> = {
  DRAFT: 'Draft',
  PENDING_APPROVAL: 'Awaiting approval',
  APPROVED: 'Approved',
  EXECUTING: 'Creating ticket',
  TICKET_CREATED: 'Ticket created',
  REJECTED: 'Rejected',
  EXPIRED: 'Expired',
  NEEDS_REVIEW: 'Needs review',
}
const outcomes: Record<string, string> = {
  APPROVAL_EXPIRED: 'The approval expired before execution.',
  AUTHORISATION_CHANGED: 'The requester or supervisor no longer has the required access.',
  RESERVATION_OR_POLICY_CHANGED: 'The reservation or its applicable policy changed.',
  PROPOSAL_CHANGED: 'The proposed resolution no longer matches the reservation.',
  EXECUTION_DENIED: 'The ticket executor could not verify the approval.',
  EXECUTION_ATTEMPTS_EXHAUSTED: 'Ticket creation failed after three attempts.',
}
const date = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'long', timeStyle: 'short', timeZone: 'Europe/London', hourCycle: 'h23',
})

export function ExceptionWorkflow({ token, role, properties, enquiry, readPassage, showQueue }: {
  token: string
  role: string
  properties: string[]
  enquiry?: Enquiry
  readPassage: (path: string) => Promise<void>
  showQueue: boolean
}) {
  const [item, setItem] = useState<Exception>()
  const [queue, setQueue] = useState<Summary[]>([])
  const [recent, setRecent] = useState<Summary[]>([])
  const [property, setProperty] = useState('')
  const [queueError, setQueueError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const id = item?.id
  const pending = item && ['PENDING_APPROVAL', 'APPROVED', 'EXECUTING'].includes(item.status)

  function queuePath() {
    return property ? `/approval-queue?property_code=${encodeURIComponent(property)}` : '/approval-queue'
  }

  useEffect(() => {
    if (role !== 'supervisor') return
    let active = true
    api<Summary[]>(queuePath(), token).then(result => { if (active) setQueue(result) })
      .catch(reason => { if (active) setQueueError(message(reason)) })
    return () => { active = false }
  }, [role, property, token])

  useEffect(() => {
    let active = true
    api<Summary[]>('/exception-requests', token).then(result => { if (active) setRecent(result) })
      .catch(reason => { if (active) setError(message(reason)) })
    return () => { active = false }
  }, [token])

  useEffect(() => {
    if (!id || !pending) return
    let active = true
    const timer = window.setInterval(() => {
      api<Exception>(`/exception-requests/${id}`, token).then(result => { if (active) setItem(result) })
        .catch(reason => { if (active) setError(message(reason)) })
    }, 1400)
    return () => { active = false; window.clearInterval(timer) }
  }, [id, pending, token])

  async function refreshQueue() {
    setQueueError('')
    try { setQueue(await api<Summary[]>(queuePath(), token)) }
    catch (reason) { setQueueError(message(reason)) }
  }

  async function open(id: string) {
    setError('')
    try { setItem(await api<Exception>(`/exception-requests/${id}`, token)) }
    catch (reason) { setError(message(reason)) }
  }

  async function mutate(path: string, method: 'POST' | 'PATCH', payload: object) {
    setBusy(true)
    setError('')
    try {
      const updated = await api<Exception>(path, token, { method, body: JSON.stringify(payload) })
      setItem(updated)
      if (path === '/exception-requests') setRecent(previous => [updated, ...previous].slice(0, 20))
      if (path.endsWith('/decision')) await refreshQueue()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  function submitForm(event: FormEvent<HTMLFormElement>, path: string, method: 'POST' | 'PATCH', fields: object) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const proposal = form.has('proposal_kind') ? { proposal: readProposal(form) ?? null } : {}
    const decision = form.has('decision') ? { decision: form.get('decision') } : {}
    void mutate(path, method, { reason: form.get('reason'), ...decision, ...proposal, ...fields })
  }

  const canDraft = enquiry?.enquiry_id && !item && enquiry.permitted_next_steps.includes('create_draft')
  const requestPath = `/exception-requests/${id}`

  return <>
    {canDraft && <section className="card result">
      <h2>Request a supervisor review</h2>
      <form onSubmit={event => submitForm(event, '/exception-requests', 'POST', { enquiry_id: enquiry.enquiry_id })}>
        <label>Reason for the exception<textarea name="reason" maxLength={1000} required /></label>
        {enquiry.resolution_options && <ResolutionProposal options={enquiry.resolution_options} />}
        <button disabled={busy}>Create exception draft</button>
      </form>
    </section>}
    {showQueue && <section className="card">
      <h1>Approval queue</h1>
      <div className="queue-controls">
        <label>Property<select value={property} onChange={event => setProperty(event.target.value)}>
          <option value="">All assigned properties</option>
          {properties.map(code => <option key={code} value={code}>{code}</option>)}
        </select></label>
        <button onClick={refreshQueue}>Refresh queue</button>
      </div>
      {queueError && <p role="alert" className="error">{queueError}</p>}
      {queue.length === 0 && <p className="queue-empty">No requests awaiting approval.</p>}
      <ul className="records">
        {queue.map(entry => <li key={entry.id}>
          <div><strong>{entry.reference}</strong><br />{entry.property_code} · Revision {entry.revision}</div>
          <button onClick={() => open(entry.id)}>Open {entry.reference}</button>
        </li>)}
      </ul>
    </section>}
    {error && <p role="alert" className="error">{error}</p>}
    {!item && !showQueue && recent.length > 0 && <section className="card result">
      <h2>Your requests</h2>
      <ul className="records">
        {recent.map(entry => <li key={entry.id}>
          <div><strong>{entry.reference}</strong><br />{entry.property_code} · Revision {entry.revision}</div>
          <button onClick={() => open(entry.id)}>Open {entry.reference}</button>
        </li>)}
      </ul>
    </section>}
    {item && <section className="card result" data-status={item.status}>
      <h2>Exception request for {item.reference}</h2>
      <p className="workflow-status" role="status">
        <strong className="status-pill">{statuses[item.status]}</strong>
        {item.ticket_reference && <> <code>{item.ticket_reference}</code></>}
      </p>
      <dl className="request-details">
        <div><dt>Property</dt><dd>{item.property_code}</dd></div>
        <div><dt>Revision</dt><dd>{item.revision}</dd></div>
        <div><dt>Reason for review</dt><dd>{item.reason}</dd></div>
        <div><dt>Simulated resolution</dt><dd>{proposalDescription(item.proposal)}</dd></div>
        {item.approval_reason && <div><dt>Supervisor’s reason</dt><dd>{item.approval_reason}</dd></div>}
        {['DRAFT', 'PENDING_APPROVAL'].includes(item.status) && <div>
          <dt>Request expires</dt><dd>{date.format(new Date(item.expires_at))}</dd>
        </div>}
      </dl>
      {item.outcome && <p>{outcomes[item.outcome]}</p>}
      {item.citations.length > 0 && <ul aria-label="Request policy citations">
        {item.citations.map(citation => {
          const path = `/policies/${citation.version_id}/sections/${citation.section_id}`
          return <li key={citation.chunk_id}><a href={`/api/v1${path}`} onClick={event => {
            event.preventDefault()
            void readPassage(path)
          }}>{citation.heading} · {citation.version}</a></li>
        })}
      </ul>}
      {item.status === 'DRAFT' && <>
        <form key={`${item.id}:${item.revision}`} onSubmit={event =>
          submitForm(event, requestPath, 'PATCH', { revision: item.revision })}>
          <label>Edit reason<textarea name="reason" defaultValue={item.reason} maxLength={1000} required /></label>
          {item.resolution_options && <ResolutionProposal options={item.resolution_options} proposal={item.proposal} />}
          <div className="actions">
            <button disabled={busy}>Save revision</button>
            <button type="button" disabled={busy} onClick={() => {
              void mutate(`${requestPath}/submit`, 'POST', { revision: item.revision })
            }}>Submit for approval</button>
          </div>
        </form>
      </>}
      {item.can_decide && <form onSubmit={event =>
        submitForm(event, `${requestPath}/decision`, 'POST', { revision: item.revision })}>
        <label htmlFor="approval-decision">Decision</label>
        <select id="approval-decision" name="decision" defaultValue="" required>
          <option value="" disabled>Choose a decision</option>
          <option value="approve">Approve</option>
          <option value="reject">Reject</option>
        </select>
        <label>Reason for the decision<textarea name="reason" maxLength={1000} required /></label>
        <button disabled={busy}>Record decision</button>
      </form>}
      <details>
        <summary>Resolution revisions</summary>
        <ol>{item.proposals.map(entry => <li key={entry.revision}>
          Revision {entry.revision} · {proposalDescription(entry.proposal)}
        </li>)}</ol>
      </details>
      <details>
        <summary>Request history</summary>
        <ol>
          {item.history.map((entry, index) => <li key={index}>
            {entry.event.toLowerCase().replaceAll('_', ' ')} · Revision {entry.revision} · {date.format(new Date(entry.occurred_at))}
          </li>)}
        </ol>
      </details>
      <div className="actions request-actions">
        <button className="text-button" onClick={() => open(item.id)}>Refresh status</button>
        <button className="text-button" onClick={() => setItem(undefined)}>Close request</button>
      </div>
      <p className="request-id">Request ID <code>{item.id}</code></p>
    </section>}
  </>
}
