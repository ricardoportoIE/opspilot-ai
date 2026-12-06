import { useEffect, useState, type FormEvent } from 'react'
import { api, message } from './api'

type Version = {
  id: number
  property_code: string
  rate_plan: string
  label: string
  title: string
  status: string
}

export function PolicyAdmin({ token }: { token: string }) {
  const [versions, setVersions] = useState<Version[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    api<Version[]>('/policy-versions', token).then(result => { if (active) setVersions(result) })
      .catch(reason => { if (active) setError(message(reason)) })
    return () => { active = false }
  }, [token])

  async function createDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = Object.fromEntries(new FormData(form))
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const version = await api<Version>('/policy-versions', token, { method: 'POST', body: JSON.stringify({
        ...fields,
        effective_from: `${fields.effective_from}:00Z`,
        effective_until: fields.effective_until ? `${fields.effective_until}:00Z` : null,
      }) })
      setVersions(previous => [version, ...previous])
      setNotice(`Draft ${version.label} created.`)
      form.reset()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  async function publish(id: number) {
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const version = await api<Version>(`/policy-versions/${id}/publish`, token, { method: 'POST' })
      setVersions(previous => previous.map(item => item.id === version.id ? version : item))
      setNotice(`Version ${version.label} published.`)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <section className="card">
      <h1>Policy administration</h1>
      <form onSubmit={createDraft}>
        <div className="field-pair">
          <label>Property<select name="property_code"><option value="YORK">York</option><option value="BATH">Bath</option></select></label>
          <label>Rate plan<select name="rate_plan"><option value="flexible">Flexible</option><option value="non_refundable">Non-refundable</option></select></label>
        </div>
        <label>Policy title<input name="title" maxLength={150} required /></label>
        <div className="field-pair">
          <label>Version label<input name="label" maxLength={40} required /></label>
          <label>Visibility<select name="visibility"><option value="property">Property colleagues</option><option value="supervisor">Supervisors</option></select></label>
        </div>
        <div className="field-pair">
          <label>Effective from (UTC)<input name="effective_from" type="datetime-local" required /></label>
          <label>Effective until (UTC, optional)<input name="effective_until" type="datetime-local" /></label>
        </div>
        <label>Policy Markdown<textarea name="markdown" aria-describedby="markdown-guide" maxLength={30000} required /></label>
        <p id="markdown-guide">Add a section identifier in square brackets after each level-two heading.</p>
        <button disabled={busy}>Create policy draft</button>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="result">{notice}</p>}
    </section>
    <section className="card result">
      <h2>Policy versions</h2>
      <ul className="records">
        {versions.map(version => <li key={version.id}>
          <div><strong>{version.title}</strong><br />{version.label} · {version.property_code} · {version.status === 'draft' ? 'Draft' : 'Published'}</div>
          {version.status === 'draft' && <button disabled={busy} onClick={() => publish(version.id)}
            aria-label={`Publish ${version.title} ${version.label}`}>Publish</button>}
        </li>)}
      </ul>
    </section>
  </>
}
