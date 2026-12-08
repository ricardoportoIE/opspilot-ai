import { StrictMode, useEffect, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiError, message } from './api'
import { CaseCentre } from './CaseCentre'
import { AssessmentAudit } from './AssessmentAudit'
import { DecisionDetails, type DecisionFacts, type PmsDetails } from './DecisionDetails'
import { ExceptionWorkflow } from './ExceptionWorkflow'
import { OperationsDashboard } from './OperationsDashboard'
import type { ResolutionOptions } from './ResolutionProposal'
import { PolicyAdmin } from './PolicyAdmin'
import './styles.css'

type User = { username: string; role: string; properties: string[]; organisation: string }
type Citation = {
  version_id: number; version: string; section_id: string; chunk_id: number; title: string; heading: string
  source_name?: string | null; source_location?: string | null
}
type Passage = { citation: Citation; passage: string }
type Enquiry = {
  resolution_options?: ResolutionOptions | null
  enquiry_id: string | null; decision: string; explanation: string; citations: Citation[]; permitted_next_steps: string[]
  details: DecisionFacts | null
  pms: PmsDetails | null
}
type EnquiryInput = { reservation_reference: string; question: string }

const labels: Record<string, string> = {
  STANDARD_ELIGIBLE: 'Eligible for a standard refund',
  EXCEPTION_REVIEW: 'Supervisor review available',
  NOT_ELIGIBLE: 'Ineligible for a standard refund',
  UNDETERMINED: 'Manual review required',
}
const roles: Record<string, string> = {
  staff: 'Front desk', supervisor: 'Supervisor', policy_admin: 'Policy administrator',
}

function App() {
  const [loadingSession, setLoadingSession] = useState(true)
  const [signInOptions, setSignInOptions] = useState<{ corporate: boolean; demo_password: boolean }>()
  const [user, setUser] = useState<User>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Enquiry>()
  const [passage, setPassage] = useState<Passage>()
  const [workspaceTab, setWorkspaceTab] = useState<'home' | 'enquiry' | 'cases' | 'operations'>('home')
  const dialogue = useRef<HTMLDialogElement>(null)
  const lastEnquiry = useRef<EnquiryInput>(null)
  const sessionGeneration = useRef(0)
  const started = useRef(false)

  useEffect(() => {
    if (passage && !dialogue.current?.open) dialogue.current?.showModal()
  }, [passage])

  useEffect(() => {
    if (started.current) return
    started.current = true
    sessionStorage.removeItem('opspilot-session')
    api<{ corporate: boolean; demo_password: boolean }>('/sso/config')
      .then(setSignInOptions).catch(reason => setError(message(reason)))
    const url = new URL(window.location.href)
    const corporateReturn = url.searchParams.get('sso') === '1'
    if (corporateReturn) {
      url.searchParams.delete('sso')
      window.history.replaceState(null, '', url.href)
    }
    async function restoreSession() {
      try {
        if (corporateReturn) await api('/sso/exchange', { method: 'POST' })
        setUser(await api<User>('/me'))
      } catch (reason) {
        if (corporateReturn || !(reason instanceof ApiError && reason.status === 401)) setError(message(reason))
      } finally {
        setLoadingSession(false)
      }
    }
    void restoreSession()
  }, [])

  function signOut() {
    sessionGeneration.current += 1
    lastEnquiry.current = null
    setUser(undefined)
    setResult(undefined)
    setPassage(undefined)
    setWorkspaceTab('home')
    setError('')
    setBusy(false)
  }

  async function endSession() {
    try {
      await api('/sessions/current', { method: 'DELETE' })
      signOut()
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) signOut()
      else setError(message(reason))
    }
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    const form = Object.fromEntries(new FormData(event.currentTarget))
    try {
      await api('/sessions?browser=true', {
        method: 'POST', body: JSON.stringify(form),
      })
      sessionGeneration.current += 1
      setUser(await api<User>('/me'))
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
    setPassage(undefined)
    setBusy(true)
    const generation = sessionGeneration.current
    const form = new FormData(event.currentTarget)
    const payload = {
      reservation_reference: String(form.get('reservation_reference')).trim(),
      question: String(form.get('question')),
    }
    try {
      const decision = await api<Enquiry>('/enquiries', { method: 'POST', body: JSON.stringify(payload) })
      if (sessionGeneration.current === generation) {
        lastEnquiry.current = payload
        setResult(decision)
      }
    } catch (reason) {
      if (sessionGeneration.current === generation) setError(message(reason))
    } finally {
      if (sessionGeneration.current === generation) setBusy(false)
    }
  }

  async function refreshFromPms() {
    const payload = lastEnquiry.current
    if (!result?.pms?.can_refresh || !payload || busy) return
    const generation = sessionGeneration.current
    setBusy(true)
    setError('')
    try {
      await api(`/pms/reservations/${encodeURIComponent(payload.reservation_reference)}/refresh`, { method: 'POST' })
      if (sessionGeneration.current !== generation) return
      setResult(undefined)
      setPassage(undefined)
      const decision = await api<Enquiry>('/enquiries', { method: 'POST', body: JSON.stringify(payload) })
      if (sessionGeneration.current === generation) setResult(decision)
    } catch (reason) {
      if (sessionGeneration.current === generation) setError(message(reason))
    } finally {
      if (sessionGeneration.current === generation) setBusy(false)
    }
  }

  async function readPassage(path: string) {
    const generation = sessionGeneration.current
    setPassage(undefined)
    setError('')
    try {
      const selected = await api<Passage>(path)
      if (sessionGeneration.current === generation) setPassage(selected)
    } catch (reason) {
      if (sessionGeneration.current === generation) setError(message(reason))
    }
  }

  const supervisor = user?.role === 'supervisor'
  const operational = user && user.role !== 'policy_admin'
  const showCases = !!operational && workspaceTab === 'cases'
  const showOperations = supervisor && workspaceTab === 'operations'
  const showQueue = supervisor && workspaceTab === 'home'
  const showEnquiry = !!operational && !showQueue && !showCases && !showOperations
  const showSignIn = !user && !loadingSession

  return <>
    <a className="skip" href="#content">Skip to content</a>
    <header className="app-header">
      <div className="header-inner">
        <div className="brand"><span className="mark" aria-hidden="true" /> OpsPilot AI</div>
        {user && <div className="session">
          <div className="session-account"><strong>{roles[user.role]}</strong><span>{user.username}</span></div>
          <button className="secondary" onClick={endSession}>Sign out</button>
        </div>}
      </div>
    </header>
    <main id="content" className={showSignIn ? 'workspace workspace--signin' : 'workspace'} tabIndex={-1}>
      {showSignIn && <div className="welcome">
        <div className="welcome-panel">
          <div className="welcome-art" aria-hidden="true"><span className="welcome-arch" /></div>
          <div className="welcome-copy">
            <p className="welcome-title">Reservation refunds</p>
            <p>Check eligibility against the booked policy and send exceptions for supervisor review.</p>
          </div>
        </div>
        <section className="signin-panel">
          <h1>Sign in</h1>
          {signInOptions?.corporate && <p><a href="/api/v1/sso/start">Sign in with your corporate account</a></p>}
          {signInOptions?.demo_password && <p>Use a synthetic demo account to open the reservation workspace.</p>}
          {signInOptions?.demo_password && <form onSubmit={signIn}>
            <label>Username<input name="username" autoComplete="username" required maxLength={80} /></label>
            <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={128} /></label>
            <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          </form>}
          {error && <p role="alert" className="error">{error}</p>}
        </section>
      </div>}
      {loadingSession && <p className="card" role="status">Opening workspace…</p>}
      {user?.role === 'policy_admin' && <PolicyAdmin properties={user.properties} />}
      {operational && <nav aria-label="Reservation workspace" className="workspace-nav">
        {supervisor && <button aria-pressed={showQueue} onClick={() => setWorkspaceTab('home')}>Approval queue</button>}
        <button aria-pressed={showEnquiry} onClick={() => setWorkspaceTab('enquiry')}>Reservation enquiries</button>
        <button aria-pressed={showCases} onClick={() => setWorkspaceTab('cases')}>Case centre</button>
        {supervisor && <button aria-pressed={showOperations} onClick={() => setWorkspaceTab('operations')}>Operations dashboard</button>}
      </nav>}
      {showOperations && <OperationsDashboard properties={user.properties}
        openCases={() => setWorkspaceTab('cases')} />}
      {showEnquiry && <section className="card">
        <h1>Reservation enquiry</h1>
        <p>Check whether a reservation qualifies for a refund.</p>
        {signInOptions?.demo_password && <div className="notice">Local demonstration. Use synthetic references only.</div>}
        <form onSubmit={enquire}>
          <label>Reservation reference<input name="reservation_reference" placeholder="DEMO-FLEX" maxLength={32} required /></label>
          <label>Question<textarea name="question" defaultValue="Does this reservation qualify for a refund?" maxLength={500} required /></label>
          <button disabled={busy}>{busy ? 'Checking…' : 'Check eligibility'}</button>
        </form>
      </section>}
      {!showSignIn && error && <p role="alert" className="error">{error}</p>}
      {showEnquiry && result && <section className="card result" data-decision={result.decision} aria-live="polite">
        <h2>{labels[result.decision] ?? result.decision}</h2>
        <p>{result.explanation}</p>
        {result.details && <DecisionDetails facts={result.details} pms={result.pms} busy={busy} onRefresh={refreshFromPms} />}
        {supervisor && result.enquiry_id && <AssessmentAudit key={result.enquiry_id} enquiryId={result.enquiry_id} />}
        {result.citations.length > 0 && <ul aria-label="Policy citations">
          {result.citations.map(item => {
            const path = `/policies/${item.version_id}/sections/${item.section_id}`
            return <li key={item.chunk_id}><a href={`/api/v1${path}`} onClick={event => {
              event.preventDefault()
              void readPassage(path)
            }}>{item.heading} · {item.title} · {item.version}</a></li>
          })}
        </ul>}
      </section>}
      {operational && <CaseCentre active={showCases}
        enquiryId={showEnquiry && result?.permitted_next_steps.includes('manual_review') ? result.enquiry_id ?? undefined : undefined}
        openCentre={() => setWorkspaceTab('cases')} />}
      {operational && !showCases && !showOperations && <ExceptionWorkflow role={user.role} properties={user.properties}
        enquiry={showEnquiry ? result : undefined} readPassage={readPassage} showQueue={!!showQueue} />}
      <dialog ref={dialogue} aria-labelledby="citation-heading" onClose={() => setPassage(undefined)}>
        {passage && <>
          <div className="dialog-heading">
            <h2 id="citation-heading">{passage.citation.heading}</h2>
            <form method="dialog"><button className="text-button">Close</button></form>
          </div>
          <p>{passage.citation.title} · {passage.citation.version}</p>
          {passage.citation.source_name && <p>{passage.citation.source_name} · {passage.citation.source_location}</p>}
          <p className="passage">{passage.passage}</p>
        </>}
      </dialog>
    </main>
  </>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
