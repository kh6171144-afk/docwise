import { documentFetch } from './api.js'
import { useState } from 'react'
import SourceViewer from './SourceViewer.jsx'

export default function PassageSearch({ api, document, documents }) {
  const selected = document?.id
  const [scope, setScope] = useState('current')
  const [checkedIds, setCheckedIds] = useState([])
  const scopedDocuments = scope === 'all' ? documents : scope === 'selected'
    ? documents.filter(file => checkedIds.includes(file.id)) : document ? [document] : []
  const hasSources = scopedDocuments.length > 0
  const collection = scope !== 'current'
  const [provider, setProvider] = useState('qwen')
  const [question, ask] = useState('')
  const [results, show] = useState(null)
  const [error, fail] = useState('')
  const [answer, setAnswer] = useState(null)
  const [citation, setCitation] = useState(null)
  const [busy, wait] = useState(false)

  function openSource(passage) {
    setCitation({
      documentId: passage.document_id ?? selected, sectionId: passage.section_id,
      label: citationLabel(passage), quote: passage.quote,
    })
  }

  function citationLabel(passage) {
    return passage.filename ? passage.filename + ' · ' + passage.source_label : passage.source_label
  }

  function clearResponse() {
    show(null)
    setAnswer(null)
    setCitation(null)
    fail('')
  }

  function changeScope(event) {
    const next = event.target.value
    if (next === 'selected' && checkedIds.length === 0 && selected) setCheckedIds([selected])
    setScope(next)
    clearResponse()
  }

  function toggleDocument(id) {
    setCheckedIds(current => current.includes(id) ? current.filter(value => value !== id) : [...current, id])
    clearResponse()
  }

  async function submit(event) {
    event.preventDefault()
    const action = event.nativeEvent.submitter?.value
    const summarizing = action === 'summarize'
    if ((!question.trim() && !summarizing) || !hasSources || (summarizing && scopedDocuments.length !== 1)) return
    wait(true)
    show(null); setAnswer(null)
    fail('')
    try {
      if (collection || action === 'answer' || summarizing) {
        const wantsAnswer = action === 'answer' || summarizing
        const endpoint = collection ? '/api/documents/' + (wantsAnswer ? 'answer' : 'search')
          : '/api/documents/' + selected + '/answer'
        const body = { question: summarizing ? 'Summarize this document' : question, provider }
        if (collection) body.document_ids = scopedDocuments.map(file => file.id)
        const response = await documentFetch(api + endpoint, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        const data = await response.json()
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Request failed.')
        if (wantsAnswer) setAnswer(data)
        else show(data)
        return
      }
      const url = api + '/api/documents/' + selected + '/search?' + new URLSearchParams({ question })
      const response = await documentFetch(url)
      if (!response.ok) throw new Error()
      show(await response.json())
    } catch (err) {
      fail(err.message || 'Request failed. Check the backend and try again.')
    } finally {
      wait(false)
    }
  }

  return <section className="panel ask-panel" id="ask" aria-labelledby="ask-title">
    <h2 id="ask-title">Ask your documents</h2>
    <form onSubmit={submit}>
      <fieldset className="ask-fields" disabled={busy}>
        <div className="document-options">
          <div className="field">
            <label htmlFor="question-scope">Search in</label>
            <select id="question-scope" value={scope} onChange={changeScope}>
              <option value="current">Current document</option>
              <option value="selected">Selected documents</option>
              <option value="all">All my documents</option>
            </select>
            {scope === 'current' && <div className="current-document">
              {document?.filename || 'Select a file in My documents'}
            </div>}
            {scope === 'all' && <p role="status">{documents.length} documents in scope</p>}
          </div>
          <div className="field">
        <label htmlFor="answer-model">Answer model</label>
        <select id="answer-model" value={provider} onChange={e => {
          setProvider(e.target.value)
          setAnswer(null)
          fail('')
        }}>
          <option value="qwen">Qwen (local)</option>
          <option value="gemini">Gemini Flash-Lite (Google)</option>
        </select>
          </div>
        </div>
        {scope === 'selected' && <fieldset className="question-document-list">
          <legend>Choose documents to search</legend>
          {documents.length === 0 && <p>Upload a document to get started.</p>}
          {documents.map(file => <label key={file.id}>
            <input type="checkbox" checked={checkedIds.includes(file.id)} onChange={() => toggleDocument(file.id)} />
            {file.filename}
          </label>)}
        </fieldset>}
        {provider === 'gemini' && (
          <p className="provider-note">Gemini receives matching excerpts for answers and extracted document text for summaries.</p>
        )}
        <div className="field question-field">
          <label htmlFor="question">Your question</label>
          <textarea id="question" value={question} maxLength={500} rows={3}
            placeholder="What would you like to know?"
            onChange={e => { ask(e.target.value); show(null); setAnswer(null) }}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && hasSources && question.trim()) {
                e.preventDefault()
                e.currentTarget.form.requestSubmit(e.currentTarget.form.querySelector('[value="answer"]'))
              }
            }} />
        </div>
        <div className="ask-actions">
          <button className="button button-primary" value="answer" disabled={!hasSources || !question.trim()}>
            Answer with citations <span aria-hidden="true">↗</span>
          </button>
          <button className="button button-secondary" disabled={!hasSources || !question.trim()}>Find passages</button>
          <button className="button button-secondary" value="summarize" disabled={scopedDocuments.length !== 1}>Summarize document</button>
        </div>
      </fieldset>
    </form>
    <div className="response-area" aria-live="polite" aria-busy={busy}>
      {busy && <p className="response-message"><span className="activity-dot" /> Looking through your document…</p>}
      {answer?.message && <p className="response-message">{answer.message}</p>}
      {answer?.claims?.map((claim, i) => <article className="response-card" key={i}>
        <p>{claim.sentence} <button type="button" className="citation-link"
          aria-label={'Open citation ' + (i + 1) + ': ' + citationLabel(claim)}
          onClick={() => openSource(claim)}>[{i + 1}]</button></p>
        <blockquote id={'evidence-' + i}>
          {claim.format === 'code' ? <pre style={{ overflowX: 'auto' }}><code>{claim.quote}</code></pre> : <p>{claim.quote}</p>}
          <cite>{citationLabel(claim)}{claim.format !== 'code' && ' · Chunk ' + (claim.passage_index + 1)}</cite>
        </blockquote>
      </article>)}
      {error && <p className="response-message response-error">{error}</p>}
      {results?.length === 0 && <p>No matching passages. Try a term used in the document.</p>}
      {results?.map(p => <article className="response-card" key={p.section_id + '-' + p.passage_index}>
        <h3><button type="button" className="citation-link" onClick={() => openSource(p)}>
          {citationLabel(p)} · Chunk {p.passage_index + 1}
        </button></h3>
        <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{p.text}</p>
      </article>)}
    </div>
    {citation && <SourceViewer api={api} citation={citation} onClose={() => setCitation(null)} />}
  </section>
}
