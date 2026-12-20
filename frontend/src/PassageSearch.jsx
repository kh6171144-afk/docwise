import { documentFetch } from './api.js'
import { useState } from 'react'
import SourceViewer from './SourceViewer.jsx'

export default function PassageSearch({ api, document }) {
  const selected = document?.id
  const [provider, setProvider] = useState('qwen')
  const [question, ask] = useState('')
  const [results, show] = useState(null)
  const [error, fail] = useState('')
  const [answer, setAnswer] = useState(null)
  const [citation, setCitation] = useState(null)
  const [busy, wait] = useState(false)

  function openSource(passage) {
    setCitation({
      documentId: selected, sectionId: passage.section_id,
      label: passage.source_label, quote: passage.quote,
    })
  }

  async function submit(event) {
    event.preventDefault()
    if (!question.trim() || !selected) return
    wait(true)
    show(null); setAnswer(null)
    fail('')
    try {
      if (event.nativeEvent.submitter?.value === 'answer') {
        const response = await documentFetch(api + '/api/documents/' + selected + '/answer', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question, provider }),
        })
        const data = await response.json()
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Answer request failed.')
        setAnswer(data)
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
    <h2 id="ask-title">Ask your document</h2>
    <form onSubmit={submit}>
      <fieldset className="ask-fields" disabled={busy}>
        <div className="document-options">
          <div className="field">
            <span className="field-label">Current document</span>
            <div className="current-document">{document?.filename || 'Select a file in My documents'}</div>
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
        {provider === 'gemini' && (
          <p className="provider-note">Answering with Gemini sends your question and matching document excerpts to Google.</p>
        )}
        <div className="field question-field">
          <label htmlFor="question">Your question</label>
          <textarea id="question" value={question} maxLength={500} rows={3}
            placeholder="What would you like to know?"
            onChange={e => { ask(e.target.value); show(null); setAnswer(null) }}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && selected && question.trim()) {
                e.preventDefault()
                e.currentTarget.form.requestSubmit(e.currentTarget.form.querySelector('[value="answer"]'))
              }
            }} />
        </div>
        <div className="ask-actions">
          <button className="button button-primary" value="answer" disabled={!selected || !question.trim()}>
            Answer with citations <span aria-hidden="true">↗</span>
          </button>
          <button className="button button-secondary" disabled={!selected || !question.trim()}>Find passages</button>
        </div>
      </fieldset>
    </form>
    <div className="response-area" aria-live="polite" aria-busy={busy}>
      {busy && <p className="response-message"><span className="activity-dot" /> Looking through your document…</p>}
      {answer?.message && <p className="response-message">{answer.message}</p>}
      {answer?.claims?.map((claim, i) => <article className="response-card" key={i}>
        <p>{claim.sentence} <button type="button" className="citation-link"
          aria-label={'Open citation ' + (i + 1) + ': ' + claim.source_label}
          onClick={() => openSource(claim)}>[{i + 1}]</button></p>
        <blockquote id={'evidence-' + i}>
          {claim.format === 'code' ? <pre style={{ overflowX: 'auto' }}><code>{claim.quote}</code></pre> : <p>{claim.quote}</p>}
          <cite>{claim.source_label}{claim.format !== 'code' && ' · Chunk ' + (claim.passage_index + 1)}</cite>
        </blockquote>
      </article>)}
      {error && <p className="response-message response-error">{error}</p>}
      {results?.length === 0 && <p>No matching passages. Try a term used in the document.</p>}
      {results?.map(p => <article className="response-card" key={p.section_id + '-' + p.passage_index}>
        <h3><button type="button" className="citation-link" onClick={() => openSource(p)}>
          {p.source_label} · Chunk {p.passage_index + 1}
        </button></h3>
        <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{p.text}</p>
      </article>)}
    </div>
    {citation && <SourceViewer api={api} citation={citation} onClose={() => setCitation(null)} />}
  </section>
}
