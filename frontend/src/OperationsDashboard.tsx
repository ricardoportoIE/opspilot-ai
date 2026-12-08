import { useEffect, useState } from 'react'
import { api, message } from './api'

type Metrics = {
  property_code: string
  open_cases: number
  overdue_cases: number
  decisions: number
  mean_decision_seconds: number | null
}
type Assessments = {
  property_code: string
  enquiries: number
  model_attempts: number
  manual_fallbacks: number
  mean_duration_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  estimated_cost_usd: number | null
}
type Dashboard = { as_of: string; days: number; case_sla_hours: number; properties: Metrics[]; assessments: Assessments[] }
const date = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/London',
})

function duration(seconds: number | null) {
  if (seconds === null) return 'No decisions'
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  const hours = Math.floor(minutes / 60)
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`
}

export function OperationsDashboard({ token, properties, openCases }: {
  token: string; properties: string[]; openCases: () => void
}) {
  const [property, setProperty] = useState('')
  const [days, setDays] = useState('7')
  const [refresh, setRefresh] = useState(0)
  const [dashboard, setDashboard] = useState<Dashboard>()
  const [error, setError] = useState('')
  const filter = new URLSearchParams({ days })
  if (property) filter.set('property_code', property)
  const query = filter.toString()

  useEffect(() => {
    let active = true
    api<Dashboard>(`/operations-dashboard?${query}`, token)
      .then(result => { if (active) setDashboard(result) })
      .catch(reason => { if (active) setError(message(reason)) })
    return () => { active = false }
  }, [query, token, refresh])

  function clear() {
    setError('')
    setDashboard(undefined)
  }

  return <section className="card">
    <h1>Operations dashboard</h1>
    <div className="queue-controls">
      <label>Property<select value={property} onChange={event => {
        clear()
        setProperty(event.target.value)
      }}>
        <option value="">All assigned properties</option>
        {properties.map(code => <option value={code} key={code}>{code}</option>)}
      </select></label>
      <label>Decision period<select value={days} onChange={event => {
        clear()
        setDays(event.target.value)
      }}>
        <option value="7">Last 7 days</option>
        <option value="30">Last 30 days</option>
      </select></label>
      <button onClick={() => { clear(); setRefresh(value => value + 1) }}>Refresh metrics</button>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {!dashboard && !error && <p role="status">Loading operations metrics…</p>}
    {dashboard && <>
      <p>Open cases become overdue after {dashboard.case_sla_hours} hours. The decision period covers supervisor approvals, rejections and manual case resolutions.</p>
      {dashboard.properties.length === 0 ? <p>You have no assigned properties.</p> :
        <div className="dashboard-table">
          <table>
            <caption>Property metrics for the last {dashboard.days} days</caption>
            <thead><tr>
              <th scope="col">Property</th>
              <th scope="col">Open cases</th>
              <th scope="col">Overdue cases</th>
              <th scope="col">Decisions</th>
              <th scope="col">Average time to first decision</th>
            </tr></thead>
            <tbody>{dashboard.properties.map(row => <tr key={row.property_code}>
              <th scope="row">{row.property_code}</th>
              <td>{row.open_cases}</td>
              <td>{row.overdue_cases}</td>
              <td>{row.decisions}</td>
              <td>{duration(row.mean_decision_seconds)}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      <p>As of <time dateTime={dashboard.as_of}>{date.format(new Date(dashboard.as_of))}</time></p>
      <button className="secondary" onClick={openCases}>Open case centre</button>
      {dashboard.assessments.length > 0 && <section className="request-actions" aria-label="AI operations">
        <h2>AI operations</h2>
        <div className="dashboard-table">
          <table>
            <caption>Assessment activity for the last {dashboard.days} days</caption>
            <thead><tr>
              <th scope="col">Property</th>
              <th scope="col">Enquiries</th>
              <th scope="col">Model attempts</th>
              <th scope="col">Manual fallbacks</th>
              <th scope="col">Mean time</th>
              <th scope="col">Reported input / output tokens</th>
              <th scope="col">Estimated chat cost (USD)</th>
            </tr></thead>
            <tbody>{dashboard.assessments.map(row => <tr key={row.property_code}>
              <th scope="row">{row.property_code}</th>
              <td>{row.enquiries}</td><td>{row.model_attempts}</td><td>{row.manual_fallbacks}</td>
              <td>{row.mean_duration_ms === null ? '—' : `${row.mean_duration_ms} ms`}</td>
              <td>{row.input_tokens ?? '—'} / {row.output_tokens ?? '—'}</td>
              <td>{row.estimated_cost_usd?.toFixed(4) ?? '—'}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </section>}
    </>}
  </section>
}
