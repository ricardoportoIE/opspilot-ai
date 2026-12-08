import { useEffect, useState, type FormEvent } from 'react'
import { api, message } from './api'

type Reply = {
  revision: number
  case_revision: number
  summary: string
  pending_facts: string[]
  body: string
  source: 'model' | 'simulated' | 'template'
  approved_at: string | null
  stale: boolean
  can_approve: boolean
}

export function CaseReply({ token, caseId, caseRevision }: { token: string; caseId: string; caseRevision: number }) {
  const [reply, setReply] = useState<Reply | null>()
  const [body, setBody] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const base = `/cases/${caseId}/reply-draft`

  useEffect(() => {
    let active = true
    api<Reply | null>(base, token).then(result => {
      if (active) {
        setReply(result)
        setBody(result?.body ?? '')
      }
    }).catch(reason => {
      if (active) setError(message(reason))
    })
    return () => { active = false }
  }, [base, token])

  async function change(method: 'POST' | 'PATCH', suffix: string, data: object) {
    setBusy(true)
    setError('')
    try {
      const result = await api<Reply>(base + suffix, token, { method, body: JSON.stringify(data) })
      setReply(result)
      setBody(result.body)
    } catch (reason) { setError(message(reason)) }
    finally { setBusy(false) }
  }

  async function copyApproved() {
    if (!reply?.approved_at || reply.stale) return
    try {
      await navigator.clipboard.writeText(reply.body)
      setCopied(true)
    } catch (reason) { setError(message(reason)) }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (reply) void change('PATCH', '', { revision: reply.revision, body })
  }

  return <section className="request-actions" aria-label="Case copilot">
    <h3>Case copilot</h3>
    {error && <p role="alert" className="error">{error}</p>}
    {reply === undefined && !error && <p>Loading guest reply…</p>}
    {reply?.stale && <p>The case or reservation has changed. Generate a new reply.</p>}
    {(reply === null || reply?.stale) && <button className="secondary" disabled={busy}
      onClick={() => change('POST', '', { case_revision: caseRevision })}>Generate guest reply</button>}
    {reply && !reply.stale && <>
      <p>{reply.summary}</p>
      {reply.pending_facts.length > 0 && <ul aria-label="Information to verify">
        {reply.pending_facts.map(fact => <li key={fact}>{fact}</li>)}
      </ul>}
      <p>{reply.source === 'model' ? 'Model-selected tone' :
        reply.source === 'simulated' ? 'Simulated model tone' : 'Fallback template'} · Revision {reply.revision}</p>
      {reply.approved_at ? <>
        <p><strong>Reply approved</strong></p>
        <p className="passage">{reply.body}</p>
        <button className="secondary" onClick={copyApproved}>{copied ? 'Copied' : 'Copy approved reply'}</button>
      </> : <form onSubmit={save}>
        <label>Guest reply draft<textarea value={body} onChange={event => setBody(event.target.value)} maxLength={4000} required /></label>
        <div className="actions">
          <button className="secondary" disabled={busy || body === reply.body}>Save reply revision</button>
          {reply.can_approve && <button type="button" disabled={busy || body !== reply.body}
            onClick={() => change('POST', '/approve', { revision: reply.revision })}>Approve guest reply</button>}
        </div>
      </form>}
    </>}
  </section>
}
