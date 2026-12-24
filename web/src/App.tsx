import { API_ORIGIN } from "./apiOrigin";
import Workspace from './Workspace'
import { FormEvent, lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { PendingApplicationTarget } from './shared'

const API = API_ORIGIN
const PublicCareersPage = lazy(() => import('./Recruitment').then(m => ({ default: m.PublicCareersPage })))

type User = { id: string; full_name: string; email: string; role: string }
type Candidate = import('./shared').Profile

function parseUser(raw: unknown): User | null {
  if (!raw || typeof raw !== 'object') return null
  const value = raw as Record<string, unknown>
  if (
    typeof value.id !== 'string' || !value.id.trim() ||
    typeof value.full_name !== 'string' ||
    typeof value.email !== 'string' ||
    typeof value.role !== 'string'
  ) {
    return null
  }
  return {
    id: value.id,
    full_name: value.full_name,
    email: value.email,
    role: value.role,
  }
}

function readCachedUser(): User | null {
  try {
    const raw = localStorage.getItem('hr_user')
    if (!raw) return null
    return parseUser(JSON.parse(raw))
  } catch {
    return null
  }
}

function readTokenSub(token: string): string | null {
  try {
    const parts = token.split('.')
    if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) return null
    const segment = parts[1]
    if (!/^[A-Za-z0-9_-]+$/.test(segment) || segment.length % 4 === 1) return null
    const base64 = segment.replace(/-/g, '+').replace(/_/g, '/')
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4)
    const binary = atob(padded)
    const bytes = Uint8Array.from(binary, (ch) => ch.charCodeAt(0))
    const decoded = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
    const payload: unknown = JSON.parse(decoded)
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return null
    const sub = (payload as Record<string, unknown>).sub
    return typeof sub === 'string' && sub.trim() ? sub : null
  } catch {
    return null
  }
}

export type ResetFragment = { present: boolean; token: string }
export type InviteFragment = { present: boolean; token: string }
export type CareersRoute = { orgSlug: string; jobSlug?: string } | null

const CAREERS_SEGMENT_RE = /^[a-z0-9][a-z0-9-]{0,120}$/

export function parseCareersHash(rawHash: string): CareersRoute {
  if (!rawHash) return null
  const clean = rawHash.startsWith('#') ? rawHash.slice(1) : rawHash
  if (!clean.startsWith('careers/')) return null
  const parts = clean.slice('careers/'.length).split('/').filter(Boolean)
  if (parts.length < 1 || parts.length > 2) return null
  const orgSlug = parts[0].trim().toLowerCase()
  if (!CAREERS_SEGMENT_RE.test(orgSlug)) return null
  if (parts.length === 1) return { orgSlug }
  const jobSlug = parts[1].trim().toLowerCase()
  if (!CAREERS_SEGMENT_RE.test(jobSlug)) return null
  return { orgSlug, jobSlug }
}

export function consumeResetFragment(): ResetFragment {
  const hash = window.location.hash
  if (!hash) return { present: false, token: '' }
  const params = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash)
  const raw = params.get('reset-password')
  if (raw === null) return { present: false, token: '' }
  params.delete('reset-password')
  const rest = params.toString()
  window.history.replaceState(null, '', window.location.pathname + window.location.search + (rest ? `#${rest}` : ''))
  return { present: true, token: raw.trim() }
}

export function consumeInviteFragment(): InviteFragment {
  const hash = window.location.hash
  if (!hash) return { present: false, token: '' }
  const params = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash)
  const raw = params.get('accept-invite')
  if (raw === null) return { present: false, token: '' }
  params.delete('accept-invite')
  const rest = params.toString()
  window.history.replaceState(null, '', window.location.pathname + window.location.search + (rest ? `#${rest}` : ''))
  return { present: true, token: raw.trim() }
}

function formatErrorDetail(detail: unknown, status: number): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg: unknown }).msg) : ''))
      .filter(Boolean)
    if (messages.length > 0) return messages.join(' ')
  }
  return `Request failed (${status})`
}

class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function request(path: string, init: RequestInit = {}, token = '') {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiError(formatErrorDetail(body.detail, response.status), response.status)
  return body
}

function isValidResetToken(value: string): boolean {
  return value.length >= 16 && value.length <= 512 && !/\s/.test(value)
}

export default function App({ initialReset, initialInvite }: { initialReset?: ResetFragment; initialInvite?: InviteFragment }) {
  const startingReset = initialReset?.present ? initialReset : null
  const [pendingInviteToken, setPendingInviteToken] = useState(
    initialInvite?.present && isValidResetToken(initialInvite.token) ? initialInvite.token : '',
  )
  const [pendingApplicationTarget, setPendingApplicationTarget] = useState<PendingApplicationTarget | null>(null)
  const [initialWorkspacePage, setInitialWorkspacePage] = useState<string>('')
  const [token, setToken] = useState(localStorage.getItem('hr_token') || '')
  const [user, setUser] = useState<User | null>(() => readCachedUser())
  const userRef = useRef<User | null>(user)
  userRef.current = user
  const [candidate, setCandidate] = useState<Candidate | null>(null)
  const [failed, setFailed] = useState(false)
  const [retry, reload] = useState(0)
  const [profileLoaded, setProfileLoaded] = useState(false)
  const [mode, setMode] = useState<'login' | 'register' | 'forgot' | 'reset'>(
    startingReset ? 'reset' : 'login',
  )
  const [resetToken, setResetToken] = useState(
    startingReset && isValidResetToken(startingReset.token) ? startingReset.token : '',
  )
  const [error, setError] = useState(
    startingReset && !isValidResetToken(startingReset.token)
      ? 'Invalid or expired password reset link.'
      : '',
  )
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [careersRoute, setCareersRoute] = useState<CareersRoute>(() =>
    startingReset ? null : parseCareersHash(window.location.hash),
  )

  function isValidCareersTarget(orgSlug: string, jobSlug: string): boolean {
    const safeOrg = orgSlug.trim().toLowerCase()
    const safeJob = jobSlug.trim().toLowerCase()
    return CAREERS_SEGMENT_RE.test(safeOrg) && CAREERS_SEGMENT_RE.test(safeJob)
  }

  function returnToCareersTarget(target: PendingApplicationTarget) {
    const safeOrg = target.orgSlug.trim().toLowerCase()
    const safeJob = target.jobSlug.trim().toLowerCase()
    if (!isValidCareersTarget(safeOrg, safeJob)) return
    window.history.replaceState(
      null,
      '',
      `${window.location.pathname}${window.location.search}#careers/${safeOrg}/${safeJob}`,
    )
    setCareersRoute({ orgSlug: safeOrg, jobSlug: safeJob })
    setPendingApplicationTarget(null)
  }

  function requestAuthForOpening(orgSlug: string, jobSlug: string, targetMode: 'login' | 'register') {
    const safeOrg = orgSlug.trim().toLowerCase()
    const safeJob = jobSlug.trim().toLowerCase()
    if (!isValidCareersTarget(safeOrg, safeJob)) return
    setPendingApplicationTarget({ orgSlug: safeOrg, jobSlug: safeJob })
    setMode(targetMode)
    setError('')
    setNotice('')
    if (window.location.hash.startsWith('#careers/')) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    setCareersRoute(null)
  }

  function requestOnboardingForOpening(orgSlug: string, jobSlug: string) {
    const safeOrg = orgSlug.trim().toLowerCase()
    const safeJob = jobSlug.trim().toLowerCase()
    if (!isValidCareersTarget(safeOrg, safeJob)) return
    setPendingApplicationTarget({ orgSlug: safeOrg, jobSlug: safeJob })
    setError('')
    setNotice('')
    if (window.location.hash.startsWith('#careers/')) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    setCareersRoute(null)
  }

  function exitCareers() {
    if (window.location.hash.startsWith('#careers/')) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    setCareersRoute(null)
  }

  function openMyApplicationsFromCareers() {
    setPendingApplicationTarget(null)
    setInitialWorkspacePage('My Applications')
    exitCareers()
  }

  useEffect(() => {
    const onHashChange = () => {
      const nextReset = consumeResetFragment()
      if (nextReset.present) {
        const valid = isValidResetToken(nextReset.token)
        setCareersRoute(null)
        setPendingApplicationTarget(null)
        setResetToken(valid ? nextReset.token : '')
        setMode('reset')
        setNotice('')
        setError(valid ? '' : 'Invalid or expired password reset link.')
        return
      }
      const nextInvite = consumeInviteFragment()
      if (nextInvite.present) {
        setCareersRoute(null)
        setPendingApplicationTarget(null)
        if (isValidResetToken(nextInvite.token)) {
          setPendingInviteToken(nextInvite.token)
          setError('')
          setNotice('Organization invitation ready. Sign in or create an account with the invited email to review it.')
        } else {
          setPendingInviteToken('')
          setNotice('')
          setError('Invalid or expired invitation link.')
        }
        return
      }
      setCareersRoute(parseCareersHash(window.location.hash))
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    if (!token) {
      setProfileLoaded(true)
      return
    }
    if (!userRef.current) {
      clearSession()
      setError('Session information is missing. Please sign in again.')
      return
    }
    setFailed(false)
    let active = true
    let cleared = false
    setProfileLoaded(false)
    request('/api/v1/auth/me', {}, token)
      .then(identity => {
        if (!active) return
        if (!identity?.user_id || identity.user_id !== userRef.current?.id) {
          cleared=true
          clearSession()
          setError('Session mismatch. Please sign in again.')
          return
        }
        setCandidate({...identity,skills:[],experience_years:0})
      })
      .catch((err:unknown)=>{
        if (!active) return
        if(err instanceof ApiError && [401,403].includes(err.status)){
          cleared=true
          clearSession()
          setError('Sign in with your organization account or use an active invitation.')
        } else {setFailed(true);setError('Unable to verify workspace access.')}
      })
      .finally(() => { if (active && !cleared) setProfileLoaded(true) })
    return () => { active = false }
  }, [token, retry])

  useEffect(() => {
    if (
      mode !== 'reset' &&
      pendingApplicationTarget &&
      token &&
      user &&
      profileLoaded &&
      candidate &&
      candidate.user_id === user.id
    ) {
      returnToCareersTarget(pendingApplicationTarget)
    }
  }, [mode, pendingApplicationTarget, token, user, profileLoaded, candidate])

  function clearSession() {
    localStorage.removeItem('hr_token')
    localStorage.removeItem('hr_user')
    userRef.current = null
    setToken('')
    setUser(null)
    setCandidate(null)
    setProfileLoaded(false)
    setPendingInviteToken('')
    setPendingApplicationTarget(null)
    setInitialWorkspacePage('')
    setMode('login')
    setNotice('')
  }

  async function authSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    const form = new FormData(e.currentTarget)
    try {
      const email = String(form.get('email')).trim().toLowerCase()
      const password = String(form.get('password'))
      if (mode === 'register') {
        await request('/api/v1/auth/register', {
          method: 'POST',
          body: JSON.stringify({ email, password, full_name: form.get('name'), invitation: pendingInviteToken || form.get('invitation'), organization_name:form.get('organization') || undefined }),
        })
      }
      const result = await request('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password, invitation:pendingInviteToken || undefined }),
      })
      if (result.joined || mode === "register") setPendingInviteToken("")
      const parsedUser = parseUser(result.user)
      if (typeof result.access_token !== 'string' || !result.access_token || !parsedUser) {
        throw new Error('Invalid sign-in response from server.')
      }
      localStorage.setItem('hr_token', result.access_token)
      localStorage.setItem('hr_user', JSON.stringify(parsedUser))
      userRef.current = parsedUser
      setToken(result.access_token)
      setUser(parsedUser)
      setCandidate(null)
      setProfileLoaded(false)
      setNotice('You are signed in.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign in')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    setBusy(true)
    try {
      await request('/api/v1/auth/logout', { method: 'POST' }, token)
    } catch {
      // Clear the local session even if the network is unavailable.
    } finally {
      clearSession()
      setBusy(false)
      setNotice('You have signed out.')
    }
  }

  async function forgotSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    const form = new FormData(e.currentTarget)
    try {
      const email = String(form.get('email') ?? '').trim().toLowerCase()
      const result = await request('/api/v1/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ email }),
      })
      setNotice(
        typeof result?.message === 'string' && result.message.trim()
          ? result.message
          : 'If an account with that email exists, a password reset link has been sent.',
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to send reset link')
    } finally {
      setBusy(false)
    }
  }

  async function resetSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setError('')
    setNotice('')
    if (!resetToken) {
      setError('Invalid or expired password reset link.')
      return
    }
    const form = new FormData(e.currentTarget)
    const newPassword = String(form.get('new_password') ?? '')
    const confirmPassword = String(form.get('confirm_password') ?? '')
    if (newPassword.length < 8 || newPassword.length > 100) {
      setError('Password must be between 8 and 100 characters.')
      return
    }
    if (new TextEncoder().encode(newPassword).length > 72) {
      setError('Password must be no more than 72 UTF-8 bytes.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    setBusy(true)
    try {
      await request('/api/v1/auth/reset-password', {
        method: 'POST',
        body: JSON.stringify({ token: resetToken, new_password: newPassword }),
      })
      setResetToken('')
      clearSession()
      setMode('login')
      setNotice('Your password has been reset. Please sign in with your new password.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to reset password')
    } finally {
      setBusy(false)
    }
  }

  const showReset = mode === 'reset'
  if (!showReset && careersRoute) {
    const validSignedInUser = Boolean(token && user)
    const hasProfile = Boolean(token && user && candidate && candidate.user_id === user.id)
    return (
      <Suspense fallback={<div className="skeleton">Loading careers…</div>}>
      <PublicCareersPage
        orgSlug={careersRoute.orgSlug}
        jobSlug={careersRoute.jobSlug}
        signedIn={validSignedInUser}
        token={validSignedInUser ? token : ''}
        userId={validSignedInUser && user ? user.id : ''}
        profileReady={hasProfile}
        onRequestAuth={requestAuthForOpening}
        onRequestCompleteProfile={requestOnboardingForOpening}
        onOpenMyApplications={openMyApplicationsFromCareers}
        onSessionExpired={() => clearSession()}
        onExit={exitCareers}
      />
      </Suspense>
    )
  }
  if (!showReset && token && !profileLoaded) return <div className="skeleton">Loading Orgix…</div>
  if (!showReset && token && failed) return <div className="shell"><p>{error}</p><button onClick={()=>reload(retry+1)}>Retry</button><button onClick={signOut}>Log out</button></div>
  const validatedUser = user && candidate && typeof candidate.user_id === 'string' && candidate.user_id === user.id ? user : null
  if (!showReset && token && validatedUser && candidate && !pendingApplicationTarget) return <Workspace key={candidate.user_id} user={validatedUser} profile={candidate} setProfile={setCandidate} logout={signOut} clear={clearSession} token={token}
    pendingInviteToken={pendingInviteToken}
    clearPendingInvite={() => setPendingInviteToken('')}
    initialPage={initialWorkspacePage}
    clearInitialPage={() => setInitialWorkspacePage('')}
    api={async(path,body,method=body?'POST':'GET')=>{
      try {
        const hasBody = body !== undefined
        return await request('/api/v1'+path,{method,...(hasBody ? { body: JSON.stringify(body) } : {})},token)
      }
      catch(e){if(e instanceof ApiError && e.status===401 && path!='/auth/change-password')clearSession()
      if(e instanceof ApiError && e.status===404 && path.startsWith('/workspace'))throw Error('This feature is unavailable on this server.')
      throw e}
    }}/>
  return <main className="shell">
    <header className="topbar">
      <a className="brand" href="#"><img className="brand-icon" src="/favicon.svg" alt="" /> Orgix <small>HR INTELLIGENCE</small></a>
      <span className="top-right">HIRE SMARTER. MANAGE EFFORTLESSLY. WORK HUMANLY. <i>✦</i></span>
    </header>
    <section className="hero">
      <div className="hero-copy">
        <p className="eyebrow">ORGIX <span>•</span> HIRE SMARTER. MANAGE EFFORTLESSLY. WORK HUMANLY.</p>
        <h1>Make room for<br /><em>better work.</em></h1>
        <p className="lede">One secure workspace for hiring teams and employees. Coordinate interviews, manage offers and support your workforce.</p>
        <div className="metrics"><div><b>01</b><small>ORG WORKSPACE</small></div><div><b>AI</b><small>AUDITED ACTIONS</small></div><div><b>∞</b><small>ROOM TO GROW</small></div></div>
      </div>
      <div className="panel">
        {showReset ? <>
          <div className="panel-head"><div><span className="step">ACCOUNT RECOVERY</span><h2>Choose a new password.</h2><p>Enter a new password for your Orgix account. Existing sessions will be signed out.</p></div><div className="spark">✧</div></div>
          {resetToken ? (
            <form onSubmit={resetSubmit} className="form">
              <label>NEW PASSWORD<input name="new_password" type="password" placeholder="At least 8 characters" autoComplete="new-password" required minLength={8} maxLength={100} /></label>
              <label>CONFIRM NEW PASSWORD<input name="confirm_password" type="password" placeholder="Re-enter your new password" autoComplete="new-password" required minLength={8} maxLength={100} /></label>
              <button className="primary" disabled={busy}>{busy ? 'Please wait…' : 'Reset password'} <span>↗</span></button>
            </form>
          ) : null}
          {error && <p className="error" role="alert">{error}</p>}{notice && <p className="notice">{notice}</p>}
          <div className="form-links">
            <button type="button" className="text-link" onClick={() => { setResetToken(''); setMode('forgot'); setError(''); setNotice('') }}>Request a new link</button>
            <button type="button" className="text-link" onClick={() => { setResetToken(''); setMode('login'); setError(''); setNotice('') }}>Back to sign in</button>
          </div>
          <p className="secure">▣ &nbsp; Your information stays private and secure.</p>
        </> : mode === 'forgot' && !token ? <>
          <div className="panel-head"><div><span className="step">ACCOUNT RECOVERY</span><h2>Reset your password.</h2><p>Enter your account email and we’ll send you a single-use reset link.</p></div><div className="spark">✧</div></div>
          <form onSubmit={forgotSubmit} className="form">
            <label>WORK EMAIL<input name="email" type="email" placeholder="you@company.com" autoComplete="email" required /></label>
            <button className="primary" disabled={busy}>{busy ? 'Please wait…' : 'Send reset link'} <span>↗</span></button>
          </form>
          {error && <p className="error" role="alert">{error}</p>}{notice && <p className="notice">{notice}</p>}
          <div className="form-links">
            <button type="button" className="text-link" onClick={() => { setMode('login'); setError(''); setNotice('') }}>Back to sign in</button>
          </div>
          <p className="secure">▣ &nbsp; Your information stays private and secure.</p>
        </> : !token ? <>
          <div className="panel-head"><div><span className="step">WELCOME</span><h2>{mode === 'login' ? 'Good to see you.' : 'Join your workspace.'}</h2><p>{mode === 'login' ? 'Sign in to continue to your HR workspace.' : 'Use your work invitation or a verified organization setup code.'}</p></div><div className="spark">✧</div></div>
          {pendingInviteToken && <p className="notice" role="status">Organization invitation detected. Sign in or create an account with the invited email to accept it.</p>}
          {pendingApplicationTarget && (
            <p className="notice" role="status">
              Sign in or create an account to return to this job opening and review what you will share before applying.{' '}
              <button type="button" className="text-link" onClick={() => returnToCareersTarget(pendingApplicationTarget)}>
                Back to opening
              </button>
            </p>
          )}
          <div className="switch"><button className={mode === 'login' ? 'active' : ''} onClick={() => { setMode('login'); setError(''); setNotice('') }}>Sign in</button><button className={mode === 'register' ? 'active' : ''} onClick={() => { setMode('register'); setError(''); setNotice('') }}>Join or set up</button></div>
          <form onSubmit={authSubmit} className="form">
            {mode==='register' && !pendingInviteToken && <>
              <label>INVITATION OR SETUP CODE<input type="password" autoComplete="off" name="invitation" required minLength={16} maxLength={512}/></label>
              <label>NEW ORGANIZATION <small>Only for owner setup codes</small><input name="organization" maxLength={120}/></label>
            </>}
            {mode === 'register' && <label>FULL NAME<input name="name" placeholder="Your name" required minLength={1} maxLength={255} /></label>}
            <label>WORK EMAIL<input name="email" type="email" placeholder="you@company.com" autoComplete="email" required /></label>
            <label>PASSWORD<input name="password" type="password" placeholder="At least 8 characters" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} required minLength={8} /></label>
            <button className="primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in to workspace' : 'Create your account'} <span>↗</span></button>
          </form>
          {mode === 'login' && <div className="form-links"><button type="button" className="text-link" onClick={() => { setMode('forgot'); setError(''); setNotice('') }}>Forgot password?</button></div>}
          {error && <p className="error">{error}</p>}{notice && <p className="notice">{notice}</p>}
          <p className="secure">▣ &nbsp; Your information stays private and secure.</p>
        </> : <>
          <button onClick={signOut}>Sign out</button>
        </>}
      </div>
    </section>
    <footer><span>ORGIX <b>·</b> HIRE SMARTER. MANAGE EFFORTLESSLY. WORK HUMANLY.</span><span>BUILT FOR PEOPLE, NOT PROCESSES</span></footer>
  </main>
}
