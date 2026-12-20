import { useEffect, useRef, useState } from 'react'

function DeleteDialog({ document, onCancel, onDelete }) {
  const dialog = useRef(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => { element.close() }
  }, [])

  async function confirmDelete() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await onDelete(document.id)
      onCancel()
    } catch (err) {
      setError(err.message || 'Could not delete the document.')
    } finally {
      setBusy(false)
    }
  }

  return <dialog className="delete-dialog" ref={dialog} aria-labelledby="delete-title"
    onCancel={event => { event.preventDefault(); if (!busy) onCancel() }}>
    <h2 id="delete-title">Delete this document?</h2>
    <p><strong>{document.filename}</strong></p>
    <p>The file and its searchable text will be removed from your workspace.</p>
    {error && <p className="response-error" role="alert">{error}</p>}
    <div className="delete-actions">
      <button className="button button-secondary" type="button" onClick={onCancel} disabled={busy} autoFocus>Cancel</button>
      <button className="button button-danger" type="button" onClick={confirmDelete} disabled={busy}>
        {busy ? 'Deleting…' : 'Delete document'}
      </button>
    </div>
  </dialog>
}

export default function DocumentLibrary({ documents, selectedId, loading, error, notice, onSelect, onDelete }) {
  const [pending, setPending] = useState(null)
  return <section className="panel library-panel" aria-labelledby="library-title">
    <h2 id="library-title">My documents</h2>
    {loading && <p role="status">Loading documents…</p>}
    {error && <p className="response-error" role="alert">{error}</p>}
    {notice && <p className="library-notice" role="status">{notice}</p>}
    {!loading && !error && !documents.length && <p>Upload a PDF or Word file to get started.</p>}
    <ul className="document-list">
      {documents.map(document => <li key={document.id} className={document.id === selectedId ? 'document-selected' : ''}>
        <button type="button" className="document-select" aria-pressed={document.id === selectedId}
          onClick={() => onSelect(document.id)}>
          {document.filename}
        </button>
        <button type="button" className="document-delete" aria-label={'Delete ' + document.filename}
          onClick={() => setPending(document)}>Delete</button>
      </li>)}
    </ul>
    {pending && <DeleteDialog document={pending} onCancel={() => setPending(null)} onDelete={onDelete} />}
  </section>
}
