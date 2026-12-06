import { StrictMode, useEffect, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'

type User = { username: string; role: string; properties: string[] }
type Enquiry = { decision: string; explanation: string; fixture_preview: boolean }

const labels: Record<string, string> = {
  STANDARD_ELIGIBLE: 'Eligible for a standard refund',
  EXCEPTION_REVIEW: 'Supervisor review available',
  NOT_ELIGIBLE: 'Ineligible for a standard refund',
  UNDETERMINED: 'Manual review required',
}
const roles: Record<string, string> = {
  staff: 'Front desk', supervisor: 'Supervisor', policy_admin: 'Policy administrator',
}

async function api<T>(path: string, token = '', options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(`/api/v1${path}`, { ...options, headers })
  if (response.status === 204) return undefined as T
  const body = await response.json()
  if (!response.ok) throw new Error(body.detail?.message ?? 'The service is temporarily unavailable.')
  return body
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'The service is temporarily unavailable.'
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem('opspilot-session') ?? '')
  const [user, setUser] = useState<User>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Enquiry>()

  useEffect(() => {
    if (!token) return
    let active = true
    api<User>('/me', token).then(account => { if (active) setUser(account) }).catch(() => {
      if (active) signOut()
    })
    return () => { active = false }
  }, [token])

  function signOut() {
    sessionStorage.removeItem('opspilot-session')
    setToken('')
    setUser(undefined)
    setResult(undefined)
    setError('')
  }

  async function endSession() {
    try {
      await api('/sessions/current', token, { method: 'DELETE' })
      signOut()
    } catch (reason) {
      setError(message(reason))
    }
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    const form = Object.fromEntries(new FormData(event.currentTarget))
    try {
      const session = await api<{ token: string }>('/sessions', '', {
        method: 'POST', body: JSON.stringify(form),
      })
      sessionStorage.setItem('opspilot-session', session.token)
      setToken(session.token)
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  async function enquire(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setResult(undefined)
    setBusy(true)
    const form = Object.fromEntries(new FormData(event.currentTarget))
    try {
      setResult(await api<Enquiry>('/enquiries', token, { method: 'POST', body: JSON.stringify(form) }))
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <a className="skip" href="#content">Skip to content</a>
    <header>
      <div className="brand"><span className="mark" aria-hidden="true">O</span> OpsPilot AI</div>
      {user && <div className="session"><span>{roles[user.role]} · {user.username}</span>
        <button className="secondary" onClick={endSession}>Sign out</button></div>}
    </header>
    <main id="content">
      {!user && !token && <section className="card">
        <h1>Sign in</h1>
        <p>Use a synthetic demo account to open the reservation workspace.</p>
        <form onSubmit={signIn}>
          <label>Username<input name="username" autoComplete="username" required maxLength={80} /></label>
          <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={128} /></label>
          <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
      </section>}
      {!user && token && <p role="status">Opening workspace…</p>}
      {user?.role === 'policy_admin' && <section className="card">
        <h1>Policy administration</h1>
        <p>This account can sign in to the policy workspace. Publishing will be available with the policy library.</p>
      </section>}
      {user && user.role !== 'policy_admin' && <section className="card">
        <h1>Reservation enquiry</h1>
        <p>Check whether a reservation qualifies for a refund.</p>
        <div className="notice">Fixture-only decision preview. Use synthetic references only.</div>
        <form onSubmit={enquire}>
          <label>Reservation reference<input name="reservation_reference" placeholder="DEMO-FLEX" maxLength={32} required /></label>
          <label>Question<textarea name="question" defaultValue="Does this reservation qualify for a refund?" maxLength={500} required /></label>
          <button disabled={busy}>{busy ? 'Checking…' : 'Check eligibility'}</button>
        </form>
      </section>}
      {error && <p role="alert" className="error">{error}</p>}
      {result && <section className="card result" aria-live="polite">
        <h2>{labels[result.decision] ?? result.decision}</h2>
        <p>{result.explanation}</p>
      </section>}
    </main>
  </>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
