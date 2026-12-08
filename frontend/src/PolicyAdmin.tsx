import { useEffect, useState, type FormEvent } from 'react'
import { api, message } from './api'
import { PolicySimulator } from './PolicySimulator'

type Version = {
  id: number
  property_code: string
  rate_plan: string
  label: string
  title: string
  status: string
  effective_from: string
  refund_notice_hours: number
}

type EditableVersion = Version & {
  visibility: string; effective_until: string | null; markdown: string
}

function utcInput(date: string | null | undefined) {
  return date ? new Date(date).toISOString().slice(0, 16) : ''
}

export function PolicyAdmin({ token, properties }: { token: string; properties: string[] }) {
  const [versions, setVersions] = useState<Version[]>([])
  const [editing, setEditing] = useState<EditableVersion>()
  const [simulation, setSimulation] = useState<Version>()
  const [ratePlan, setRatePlan] = useState('flexible')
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
        refund_notice_hours: Number(fields.refund_notice_hours ?? 48),
        effective_from: `${fields.effective_from}:00Z`,
        effective_until: fields.effective_until ? `${fields.effective_until}:00Z` : null,
      }) })
      setVersions(previous => editing ? previous.map(item => item.id === version.id ? version : item)
        : [version, ...previous])
      setNotice(`Draft ${version.label} ${editing ? 'updated' : 'created'}.`)
      setEditing(undefined)
      setRatePlan('flexible')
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

  async function publish(id: number, asSuccessor = false) {
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const suffix = asSuccessor ? '?replace_open_window=true' : ''
      const version = await api<Version>(`/policy-versions/${id}/publish${suffix}`, token, { method: 'POST' })
      setVersions(previous => previous.map(item => item.id === version.id ? version : item))
      if (simulation?.id === id) setSimulation(undefined)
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
          <label>Property<select name="property_code" defaultValue={properties.includes('YORK') ? 'YORK' : properties[0]}>
            {properties.map(code => <option key={code} value={code}>{code}</option>)}
          </select></label>
          <label>Rate plan<select name="rate_plan" value={ratePlan} onChange={event => setRatePlan(event.target.value)}><option value="flexible">Flexible</option><option value="non_refundable">Non-refundable</option></select></label>
        </div>}
        <label>Policy title<input name="title" maxLength={150} defaultValue={editing?.title} required /></label>
        {(editing?.rate_plan ?? ratePlan) === 'flexible' && <label>Refund notice (hours)
          <input name="refund_notice_hours" type="number" min={1} max={720} defaultValue={editing?.refund_notice_hours ?? 48} required />
        </label>}
        <div className="field-pair">
          <label>Version label<input name="label" maxLength={40} defaultValue={editing?.label} required /></label>
          <label>Visibility<select name="visibility" defaultValue={editing?.visibility}><option value="property">Property colleagues</option><option value="supervisor">Supervisors</option></select></label>
        </div>
        <div className="field-pair">
          <label>Effective from (UTC)<input name="effective_from" type="datetime-local" defaultValue={utcInput(editing?.effective_from)} required /></label>
          <label>Effective until (UTC, optional)<input name="effective_until" type="datetime-local" defaultValue={utcInput(editing?.effective_until)} /></label>
        </div>
        <label>Policy Markdown<textarea name="markdown" aria-describedby="markdown-guide" maxLength={30000} defaultValue={editing?.markdown} required /></label>
        <p id="markdown-guide">Add a section identifier after each level-two heading. Use the same notice window in the flexible reservation clauses.</p>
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
          <div><strong>{version.title}</strong><br />{version.label} · {version.property_code} · {version.status === 'draft' ? 'Draft' : 'Published'}
            {version.rate_plan === 'flexible' && <> · {version.refund_notice_hours} h notice</>}</div>
          {version.status === 'draft' && <div className="actions">
            <button className="text-button" disabled={busy} onClick={() => edit(version.id)}
              aria-label={`Edit ${version.title} ${version.label}`}>Edit</button>
            <button className="text-button" disabled={busy} onClick={() => setSimulation(version)}
              aria-label={`Simulate ${version.title} ${version.label}`}>Simulate</button>
            <button disabled={busy} onClick={() => publish(version.id)}
              aria-label={`Publish ${version.title} ${version.label}`}>Publish</button>
            {new Date(version.effective_from).getTime() > Date.now() &&
              <button className="text-button" disabled={busy} onClick={() => publish(version.id, true)}
                aria-label={`Publish successor ${version.title} ${version.label}`}>Publish successor</button>}
          </div>}
        </li>)}
      </ul>
    </section>
    {simulation && <PolicySimulator key={simulation.id} token={token} version={simulation}
      close={() => setSimulation(undefined)} />}
  </>
}
