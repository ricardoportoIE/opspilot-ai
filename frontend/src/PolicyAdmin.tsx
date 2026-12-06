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

type EditableVersion = Version & {
  visibility: string; effective_from: string; effective_until: string | null; markdown: string
}

function utcInput(date: string | null | undefined) {
  return date ? new Date(date).toISOString().slice(0, 16) : ''
}

export function PolicyAdmin({ token }: { token: string }) {
  const [versions, setVersions] = useState<Version[]>([])
  const [editing, setEditing] = useState<EditableVersion>()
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
      const path = editing ? `/policy-versions/${editing.id}` : '/policy-versions'
      const version = await api<Version>(path, token, { method: editing ? 'PATCH' : 'POST', body: JSON.stringify({
        ...fields,
        effective_from: `${fields.effective_from}:00Z`,
        effective_until: fields.effective_until ? `${fields.effective_until}:00Z` : null,
      }) })
      setVersions(previous => editing ? previous.map(item => item.id === version.id ? version : item)
        : [version, ...previous])
      setNotice(`Draft ${version.label} ${editing ? 'updated' : 'created'}.`)
      setEditing(undefined)
      form.reset()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  async function edit(id: number) {
    setError('')
    setNotice('')
    try { setEditing(await api<EditableVersion>(`/policy-versions/${id}`, token)) }
    catch (reason) { setError(message(reason)) }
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
      <form key={editing?.id ?? 'new'} onSubmit={createDraft}>
        {!editing && <div className="field-pair">
          <label>Property<select name="property_code"><option value="YORK">York</option><option value="BATH">Bath</option></select></label>
          <label>Rate plan<select name="rate_plan"><option value="flexible">Flexible</option><option value="non_refundable">Non-refundable</option></select></label>
        </div>}
        <label>Policy title<input name="title" maxLength={150} defaultValue={editing?.title} required /></label>
        <div className="field-pair">
          <label>Version label<input name="label" maxLength={40} defaultValue={editing?.label} required /></label>
          <label>Visibility<select name="visibility" defaultValue={editing?.visibility}><option value="property">Property colleagues</option><option value="supervisor">Supervisors</option></select></label>
        </div>
        <div className="field-pair">
          <label>Effective from (UTC)<input name="effective_from" type="datetime-local" defaultValue={utcInput(editing?.effective_from)} required /></label>
          <label>Effective until (UTC, optional)<input name="effective_until" type="datetime-local" defaultValue={utcInput(editing?.effective_until)} /></label>
        </div>
        <label>Policy Markdown<textarea name="markdown" aria-describedby="markdown-guide" maxLength={30000} defaultValue={editing?.markdown} required /></label>
        <p id="markdown-guide">Add a section identifier in square brackets after each level-two heading.</p>
        <div className="actions">
          <button disabled={busy}>{editing ? 'Save policy draft' : 'Create policy draft'}</button>
          {editing && <button className="text-button" type="button" onClick={() => setEditing(undefined)}>Cancel edit</button>}
        </div>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="result">{notice}</p>}
    </section>
    <section className="card result">
      <h2>Policy versions</h2>
      <ul className="records">
        {versions.map(version => <li key={version.id}>
          <div><strong>{version.title}</strong><br />{version.label} · {version.property_code} · {version.status === 'draft' ? 'Draft' : 'Published'}</div>
          {version.status === 'draft' && <div className="actions">
            <button className="text-button" disabled={busy} onClick={() => edit(version.id)}
              aria-label={`Edit ${version.title} ${version.label}`}>Edit</button>
            <button disabled={busy} onClick={() => publish(version.id)}
              aria-label={`Publish ${version.title} ${version.label}`}>Publish</button>
          </div>}
        </li>)}
      </ul>
    </section>
  </>
}
