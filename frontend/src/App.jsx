import { useEffect, useRef, useState } from 'react'

import PassageSearch from './PassageSearch.jsx'
import DocumentLibrary from './DocumentLibrary.jsx'
import AuthScreen from './AuthScreen.jsx'
import { documentFetch, SIGN_IN_REQUIRED } from './api.js'

const API_BASE_URL = ''

function Workspace({ user, onSignOut, signingOut, signOutError }) {
  const fileInputRef = useRef(null)
  const [uploadState, setUploadState] = useState('idle')
  const [uploadMessage, setUploadMessage] = useState('')

  const [documents, setDocuments] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [libraryLoading, setLibraryLoading] = useState(true)
  const [libraryError, setLibraryError] = useState('')
  const [libraryNotice, setLibraryNotice] = useState('')
  const [preview, setPreview] = useState(null)
  const selectedDocument = documents.find(document => document.id === selectedId) || null

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await documentFetch(API_BASE_URL + '/api/documents', { signal: controller.signal })
        if (!response.ok) throw new Error('Could not load your document library.')
        const items = await response.json()
        if (controller.signal.aborted) return
        setDocuments(items)
        setSelectedId(items[0]?.id ?? null)
      } catch (error) {
        if (!controller.signal.aborted) setLibraryError(error.message)
      } finally {
        if (!controller.signal.aborted) setLibraryLoading(false)
      }
    }
    load()
    return () => controller.abort()
  }, [])

  async function deleteDocument(id) {
    setLibraryNotice('')
    const response = await documentFetch(API_BASE_URL + '/api/documents/' + id, { method: 'DELETE' })
    if (!response.ok) {
      const result = await response.json().catch(() => null)
      throw new Error(typeof result?.detail === 'string' ? result.detail : 'Could not delete the document.')
    }
    const pending = response.status === 202 ? await response.json().catch(() => null) : null
    setDocuments(current => current.filter(document => document.id !== id))
    setSelectedId(current => current === id ? null : current)
    setPreview(current => current?.id === id ? null : current)
    setUploadMessage('')
    setLibraryNotice(pending?.message || 'Document deleted.')
  }

  async function handleFileChange(event) {
    const file = event.target.files?.[0]
    if (!file) return

    setPreview(null)
    setUploadState('uploading')
    setUploadMessage('Reading document text…')

    const formData = new FormData()
    formData.append('file', file)

    try {
      const response = await documentFetch(API_BASE_URL + '/api/documents', {
        method: 'POST',
        body: formData,
      })
      const result = await response.json()

      if (!response.ok) {
        throw new Error(result.detail || 'The upload could not be completed.')
      }

      setDocuments(current => [{ id: result.id, filename: result.filename }, ...current])
      setSelectedId(result.id)
      setPreview(result.preview ? { ...result.preview, id: result.id } : null)
      setUploadState('success')
      setUploadMessage(
        result.filename + ' is ready to search.',
      )
    } catch (error) {
      setUploadState('error')
      setUploadMessage(error.message || 'Could not connect to the backend.')
    } finally {
      // Let the user select the same file again if they want to retry.
      event.target.value = ''
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Docwise home">
          <span className="brand-mark" aria-hidden="true"><i /></span>
          Docwise<span className="brand-period" aria-hidden="true">.</span>
        </a>
        <div className="account-actions">
          <span>{user.username}</span>
          <button type="button" className="button button-secondary" disabled={signingOut} onClick={onSignOut}>
            {signingOut ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
      </header>
      {signOutError && <p role="alert" className="response-error">{signOutError}</p>}

      <section className="hero" aria-labelledby="welcome-title">
        <div className="hero-copy">
          <h1 id="welcome-title">Good questions.<br /><em>Grounded answers.</em></h1>
          <p>Find what matters in your PDFs and Word documents. Every cited answer leads back to the source.</p>
        </div>
        <div className="hero-art" aria-hidden="true">
          <span className="orbit" />
          <span className="sheet sheet-back" />
          <span className="sheet sheet-front"><i /><i /><i /><i /><i /></span>
          <span className="art-spark">✦</span>
        </div>
      </section>

      <div className="workspace">
        <aside className="workspace-sidebar" aria-label="Uploads">
          <section className="panel upload-panel">
            <span className="upload-icon" aria-hidden="true">↑</span>
            <h2>Add a document</h2>
            <p>PDF or Word (.docx)<br />Up to 20 MiB</p>
            <input
              ref={fileInputRef}
              className="file-input"
              type="file"
              accept=".pdf,application/pdf,.docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              onChange={handleFileChange}
              aria-label="Choose a PDF or DOCX file"
              tabIndex={-1}
            />
            <button className="button button-primary" type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploadState === 'uploading' || libraryLoading}>
              {uploadState === 'uploading' ? 'Uploading…' : 'Choose a file'}
            </button>
            {uploadMessage && (
              <p className={'upload-message ' + uploadState} role="status">{uploadMessage}</p>
            )}
          </section>

          <DocumentLibrary documents={documents} selectedId={selectedId} loading={libraryLoading}
            error={libraryError} notice={libraryNotice} onSelect={setSelectedId} onDelete={deleteDocument} />

          {preview?.id === selectedId && preview && (
            <details className="panel preview-panel">
              <summary>Upload preview · {preview.source}</summary>
              <p>{preview.text}</p>
            </details>
          )}
        </aside>

        <PassageSearch key={selectedId} api={API_BASE_URL} document={selectedDocument} documents={documents} />
      </div>
    </main>
  )
}

export default function App() {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    const resetUser = () => setUser(null)
    window.addEventListener(SIGN_IN_REQUIRED, resetUser)
    async function load() {
      try {
        const response = await fetch('/api/auth/me', { signal: controller.signal })
        if (response.status === 401) return
        if (!response.ok) throw new Error('Could not connect to Docwise.')
        const account = await response.json()
        if (!controller.signal.aborted) setUser(account)
      } catch (error) {
        if (!controller.signal.aborted) setLoadError(error.message)
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    load()
    return () => {
      controller.abort()
      window.removeEventListener(SIGN_IN_REQUIRED, resetUser)
    }
  }, [])

  async function signOut() {
    if (signingOut) return
    setSigningOut(true)
    setSignOutError('')
    try {
      const response = await fetch('/api/auth/logout', { method: 'POST' })
      if (!response.ok) throw new Error('Sign-out failed. Try again.')
      setUser(null)
    } catch (error) {
      setSignOutError(error.message)
    } finally {
      setSigningOut(false)
    }
  }

  if (loading) return <main className="page-shell app-status"><p role="status">Opening Docwise…</p></main>
  if (loadError) return <main className="page-shell app-status">
    <p role="alert">{loadError}</p>
    <button className="button button-primary" onClick={() => window.location.reload()}>Try again</button>
  </main>
  if (!user) return <AuthScreen onSignIn={setUser} />
  return <Workspace user={user} onSignOut={signOut} signingOut={signingOut} signOutError={signOutError} />
}
