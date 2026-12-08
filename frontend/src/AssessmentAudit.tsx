import { useState } from 'react'
import { api, message } from './api'

type Audit = {
  model: string
  embedding_model: string
  prompt_version: string
  policy_version_id: number | null
  model_attempted: boolean
  retrieved_ids: number[]
  cited_ids: number[]
  correlation_id: string
}

export function AssessmentAudit({ token, enquiryId }: { token: string; enquiryId: string }) {
  const [audit, setAudit] = useState<Audit>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function load() {
    setLoading(true)
    setError('')
    try { setAudit(await api<Audit>(`/enquiries/${enquiryId}/assessment-audit`, token)) }
    catch (reason) { setError(message(reason)) }
    finally { setLoading(false) }
  }

  return <section aria-label="Assessment audit">
    <h3>Assessment audit</h3>
    {!audit && <button className="secondary" disabled={loading} onClick={load}>View assessment audit</button>}
    {error && <p role="alert" className="error">{error}</p>}
    {audit && <dl className="request-details">
      <div><dt>Model</dt><dd>{audit.model_attempted ? audit.model : 'Assessment not attempted'}</dd></div>
      <div><dt>Embedding model</dt><dd>{audit.embedding_model}</dd></div>
      <div><dt>Prompt version</dt><dd>{audit.prompt_version}</dd></div>
      <div><dt>Policy version ID</dt><dd>{audit.policy_version_id ?? 'Unavailable'}</dd></div>
      <div><dt>Retrieved passage IDs</dt><dd>{audit.retrieved_ids.join(', ') || 'None'}</dd></div>
      <div><dt>Cited passage IDs</dt><dd>{audit.cited_ids.join(', ') || 'None'}</dd></div>
      <div><dt>Correlation ID</dt><dd><code>{audit.correlation_id}</code></dd></div>
    </dl>}
  </section>
}
