import { useState } from 'react'

export default function AuthScreen({ onSignIn }) {
  const [mode, setMode] = useState('login')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const signingUp = mode === 'signup'

  function switchMode(next) {
    setMode(next)
    setPassword('')
    setNotice('')
    setError('')
  }

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const response = await fetch('/api/auth/' + mode, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })
      const data = await response.json()
      if (!response.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Check your username and password.')
      }
      if (signingUp) {
        switchMode('login')
        setUsername(data.username)
        setNotice('Account created. Sign in with your new password.')
      } else {
        onSignIn(data)
      }
    } catch (err) {
      setError(err.message || 'Could not reach Docwise.')
    } finally {
      setBusy(false)
    }
  }

  return <main className="page-shell">
    <header className="topbar">
      <a className="brand" href="/" aria-label="Docwise home">
        <span className="brand-mark" aria-hidden="true"><i /></span>
        Docwise<span className="brand-period" aria-hidden="true">.</span>
      </a>
    </header>
    <div className="auth-grid">
      <section className="auth-intro">
        <h1>Good questions.<br /><em>Grounded answers.</em></h1>
        <p>Sign in to work with your documents and open the sources behind your answers.</p>
        <div className="hero-art" aria-hidden="true">
          <span className="orbit" />
          <span className="sheet sheet-back" />
          <span className="sheet sheet-front"><i /><i /><i /><i /><i /></span>
          <span className="art-spark">✦</span>
        </div>
      </section>
      <section className="panel auth-panel" aria-labelledby="auth-title">
        <h2 id="auth-title">{signingUp ? 'Create an account' : 'Sign in'}</h2>
        <form onSubmit={submit} className="auth-form">
          <fieldset disabled={busy} className="ask-fields">
            <div className="field">
              <label htmlFor="auth-username">Username</label>
              <input id="auth-username" value={username}
                autoComplete="username" autoCapitalize="none" spellCheck={false}
                required maxLength={32} onChange={e => setUsername(e.target.value)} />
            </div>
            <div className="field" key={mode}>
              <label htmlFor="auth-password">Password</label>
              <input id="auth-password" value={password} type="password"
                autoComplete={signingUp ? 'new-password' : 'current-password'}
                required minLength={signingUp ? 8 : undefined} maxLength={128}
                aria-describedby={signingUp ? 'password-rule' : undefined}
                onChange={e => setPassword(e.target.value)} />
              {signingUp && <small id="password-rule">Use 8 or more characters, including at least 3 letters, 1 number, and 1 of these symbols: . @ _ * &amp; ^ % $ # !</small>}
            </div>
            <button className="button button-primary">
              {busy ? 'Please wait…' : signingUp ? 'Create account' : 'Sign in'}
            </button>
          </fieldset>
        </form>
        {notice && <p className="auth-notice" role="status">{notice}</p>}
        {error && <p className="response-message response-error" role="alert">{error}</p>}
        <p className="auth-switch">
          {signingUp ? 'Have an account?' : 'New to Docwise?'}{' '}
          <button className="citation-link" type="button" disabled={busy}
            onClick={() => switchMode(signingUp ? 'login' : 'signup')}>
            {signingUp ? 'Sign in' : 'Sign up'}
          </button>
        </p>
      </section>
    </div>
  </main>
}
