import { useState, type FormEvent } from 'react'
import { api, message } from './api'

type Outcome = { version: string; refund_notice_hours: number; decision: string; evidence_supported: boolean }
type Comparison = { draft: Outcome; current: Outcome | null }

const decisions: Record<string, string> = {
  STANDARD_ELIGIBLE: 'Standard refund eligible',
  EXCEPTION_REVIEW: 'Supervisor review required',
  NOT_ELIGIBLE: 'Standard refund ineligible',
  UNDETERMINED: 'Manual review required',
}

export function PolicySimulator({ token, version, close }: {
  token: string
  version: { id: number; title: string; rate_plan: string }
  close: () => void
}) {
  const [comparison, setComparison] = useState<Comparison>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setComparison(undefined)
    setError('')
    setBusy(true)
    try {
      setComparison(await api<Comparison>(`/policy-versions/${version.id}/simulate`, token, {
        method: 'POST', body: JSON.stringify({ minutes_before_check_in: Number(data.get('minutes')) }),
      }))
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  function outcome(result: Outcome) {
    return <p>{result.version} · {decisions[result.decision]}
      {version.rate_plan === 'flexible' && <> · {result.refund_notice_hours} hours’ notice</>}
      {!result.evidence_supported && <> · Decision clause unavailable</>}
    </p>
  }

  return <section className="card result">
    <h2>Simulate {version.title}</h2>
    <p>Compare a synthetic confirmed reservation under both policies.</p>
    <form onSubmit={simulate}>
      <label>Minutes before check-in<input type="number" name="minutes" min={0} max={525600} defaultValue={2160} required /></label>
      <div className="actions">
        <button disabled={busy}>Run simulation</button>
        <button className="text-button" type="button" onClick={close}>Close simulator</button>
      </div>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {comparison && <div className="request-actions" aria-live="polite">
      <h3>Draft outcome</h3>
      {outcome(comparison.draft)}
      <h3>Current published outcome</h3>
      {comparison.current ? outcome(comparison.current) : <p>No policy is currently effective.</p>}
    </div>}
  </section>
}
