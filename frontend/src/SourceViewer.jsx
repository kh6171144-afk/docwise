import { documentFetch } from './api.js'
import { useEffect, useRef, useState } from 'react'

function SourceText({ text, quote }) {
  const words = quote?.trim().split(/\s+/).filter(Boolean)
  const escaped = words?.map(word => word.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, '\\$&'))
  const match = escaped?.length && text.match(new RegExp(escaped.join('\\s+'), 'u'))
  return <pre className="source-text">{match ? <>
    {text.slice(0, match.index)}<mark>{match[0]}</mark>{text.slice(match.index + match[0].length)}
  </> : text}</pre>
}

export default function SourceViewer({ api, citation, onClose }) {
  const dialog = useRef(null)
  const [source, setSource] = useState(null)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState(null)

  useEffect(() => {
    const view = dialog.current
    view.showModal()
    return () => { view.close() }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    let objectUrl
    const path = '/api/documents/' + citation.documentId + '/sources/' + citation.sectionId
    async function load() {
      try {
        const response = await documentFetch(api + path, { signal: controller.signal })
        if (!response.ok) throw new Error('Could not load the cited source.')
        const resolved = await response.json()
        if (controller.signal.aborted) return
        setSource(resolved)
        if (resolved.kind === 'pdf' && citation.quote) {
          try {
            const highlighted = await documentFetch(api + path + '/pdf-preview', {
              method: 'POST', signal: controller.signal,
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ quote: citation.quote }),
            })
            if (!highlighted.ok) throw new Error('Highlight unavailable')
            const blob = await highlighted.blob()
            if (controller.signal.aborted) return
            objectUrl = URL.createObjectURL(blob)
            setPreview({ url: objectUrl })
          } catch {
            if (!controller.signal.aborted) setPreview({ unavailable: true })
          }
        }
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message)
      }
    }
    load()
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [api, citation])

  const isPdf = source?.kind === 'pdf'
  const preparingHighlight = isPdf && citation.quote && !preview
  const pdfUrl = isPdf && !preparingHighlight
    ? (preview?.url || api + '/api/documents/' + citation.documentId + '/pdf') + '#page=' + source.page_number
    : null

  return <dialog ref={dialog} className="source-viewer" aria-labelledby="source-title"
    onCancel={event => { event.preventDefault(); onClose() }}>
    <header className="source-header">
      <h2 id="source-title">{source?.source_label || citation.label || 'Citation source'}</h2>
      <button type="button" onClick={onClose} autoFocus>Close</button>
    </header>
    {error ? <p role="alert">{error}</p> : !source && <p role="status">Loading source…</p>}
    {source && <>
      <p className="source-filename">{source.filename}</p>
      {preparingHighlight && <p role="status">Highlighting the cited text…</p>}
      {preview?.unavailable && <p>The PDF highlight is unavailable. You can find the quote in the extracted text below.</p>}
      {pdfUrl && <>
        <p><a href={pdfUrl} target="_blank" rel="noreferrer">Open PDF at page {source.page_number}</a></p>
        <iframe className="source-pdf" src={pdfUrl} title={source.filename + ', page ' + source.page_number} />
      </>}
      {source.sections.map(section => {
        const cited = section.id === source.section_id
        const content = <SourceText text={section.text} quote={cited ? citation.quote : null} />
        return isPdf
          ? <details key={section.id}><summary>Read extracted page text</summary>{content}</details>
          : <section key={section.id} className={cited ? 'source-section cited-section' : 'source-section'}>
              <h3>{section.label}{cited && ' · Cited section'}</h3>
              {content}
            </section>
      })}
    </>}
  </dialog>
}
