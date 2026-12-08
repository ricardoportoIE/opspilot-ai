import { useEffect, useState, type FormEvent } from 'react'
import { CaseReply } from './CaseReply'
import { api, message } from './api'

type Action = 'claim' | 'request_information' | 'provide_information' | 'resolve'
type CaseSummary = {
  id: string
  reference: string
  property_code: string
  status: string
  revision: number
  reason: string
  assignee: string | null
}
type CaseDetail = CaseSummary & {
  actions: Action[]
  history: { action: string; actor: string; occurred_at: string; note: string | null }[]
}

const states: Record<string, string> = {
  OPEN: 'Open', IN_REVIEW: 'In review', WAITING_INFORMATION: 'Waiting for information', RESOLVED: 'Resolved',
}
const reasons: Record<string, string> = {
  APPLICABLE_POLICY_UNAVAILABLE: 'The booked policy could not be verified.',
  RESERVATION_STATE_UNSUPPORTED: 'The reservation state needs manual review.',
  DECISION_EVIDENCE_MISSING: 'The enquiry needs more policy evidence.',
  RETRIEVAL_UNAVAILABLE: 'The policy evidence was temporarily unavailable.',
  MODEL_UNAVAILABLE: 'The assessment service was temporarily unavailable.',
  MODEL_ABSTAINED_OR_UNVERIFIED: 'The assessment could not verify the evidence.',
}
const actionLabels: Record<Action, string> = {
  claim: 'Take case', request_information: 'Request information', provide_information: 'Provide information',
  resolve: 'Resolve case',
}
const timelineLabels: Record<string, string> = {
  opened: 'Opened', claim: 'Assigned', request_information: 'Information requested',
  provide_information: 'Information provided', resolve: 'Resolved',
}
const date = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/London',
})

export function CaseCentre({ token, active, enquiryId, openCentre }: {
  token: string
  active: boolean
  enquiryId?: string
  openCentre: () => void
}) {
  const [records, setRecords] = useState<CaseSummary[]>([])
  const [item, setItem] = useState<CaseDetail>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!active) return
    let current = true
    api<CaseSummary[]>('/cases', token).then(result => { if (current) setRecords(result) })
      .catch(reason => { if (current) setError(message(reason)) })
    return () => { current = false }
  }, [active, token])

  function update(result: CaseDetail) {
    setItem(result)
    setRecords(previous => [result, ...previous.filter(record => record.id !== result.id)])
  }

  async function sendForReview() {
    setBusy(true)
    setError('')
    try {
      update(await api<CaseDetail>('/cases', token, { method: 'POST', body: JSON.stringify({ enquiry_id: enquiryId }) }))
      openCentre()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  async function loadCase(id: string) {
    setError('')
    try {
      update(await api<CaseDetail>(`/cases/${id}`, token))
    } catch (reason) {
      setError(message(reason))
    }
  }

  async function act(action: Action, note?: string) {
    if (!item) return
    setBusy(true)
    setError('')
    try {
      update(await api<CaseDetail>(`/cases/${item.id}/actions`, token, {
        method: 'POST', body: JSON.stringify({ action, note, revision: item.revision }),
      }))
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    void act(data.get('case_action') as Action, String(data.get('case_note') ?? ''))
  }

  const noteActions = item?.actions.filter(action => action !== 'claim') ?? []
  if (!active && !enquiryId) return null

  return <>
    {!active && <section className="card result">
      <h2>Manual review</h2>
      <button disabled={busy} onClick={sendForReview}>Send to manual review</button>
    </section>}
    {error && <p className="error" role="alert">{error}</p>}
    {active && <section className="card">
      <h1>Case centre</h1>
      {records.length === 0 && <p>No manual review cases.</p>}
      <ul className="records">
        {records.map(record => <li key={record.id}>
          <div><strong>{record.reference}</strong><br />{record.property_code} · {states[record.status]}{record.assignee && ` · ${record.assignee}`}</div>
          <button onClick={() => loadCase(record.id)}>Open case for {record.reference}</button>
        </li>)}
      </ul>
    </section>}
    {active && item && <section className="card result">
      <h2>Manual case for {item.reference}</h2>
      <p className="workflow-status" role="status"><strong className="status-pill">{states[item.status]}</strong>
        {item.assignee && <span>Assigned to {item.assignee}</span>}</p>
      <p>{reasons[item.reason] ?? 'The enquiry requires manual review.'}</p>
      <div className="actions request-actions">
        {item.actions.includes('claim') && <button disabled={busy} onClick={() => act('claim')}>Take case</button>}
        <button className="text-button" onClick={() => loadCase(item.id)}>Refresh case</button>
      </div>
      {noteActions.length > 0 && <form className="request-actions" key={`${item.id}:${item.revision}`} onSubmit={submit}>
        <label htmlFor="case-action">Case action</label>
        <select id="case-action" name="case_action" defaultValue={noteActions[0]}>
          {noteActions.map(action => <option key={action} value={action}>{actionLabels[action]}</option>)}
        </select>
        <label>Case note<textarea name="case_note" maxLength={1000} required /></label>
        <button disabled={busy}>Record case update</button>
      </form>}
      <h3>Case history</h3>
      <ol>
        {item.history.map((entry, index) => <li key={index}>
          {timelineLabels[entry.action]} · {entry.actor} · <time dateTime={entry.occurred_at}>{date.format(new Date(entry.occurred_at))}</time>
          {entry.note && <p className="passage">{entry.note}</p>}
        </li>)}
      </ol>
      <CaseReply key={`${item.id}:${item.revision}`} token={token} caseId={item.id} caseRevision={item.revision} />
    </section>}
  </>
}
