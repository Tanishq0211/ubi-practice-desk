import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUp, ArrowUpRight, FileText, MessageSquareText } from "lucide-react"
import { api, documentPath, errorText, send, type ChatEntry, type Citation, type DocumentEntry } from "./api"
import { Empty, ErrorNotice, Heading, Loading, PagePreview } from "./components"

export function Chat({ base, documents, viewSource }: {
  base: string
  documents: DocumentEntry[]
  viewSource: (id: string, page: number) => void
}) {
  const [entries, setEntries] = useState<ChatEntry[] | null>(null)
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState("")
  const [active, setActive] = useState<Citation | null>(null)
  const [error, setError] = useState("")
  const [waiting, setWaiting] = useState(false)
  const messages = useRef<HTMLDivElement>(null)
  const endpoint = base + "/chat"
  const ready = documents.filter(document => document.status === "ready")

  useEffect(() => {
    const abort = new AbortController()
    api<ChatEntry[]>(endpoint, { signal: abort.signal }).then(setEntries).catch(error => {
      if (!abort.signal.aborted) setError(errorText(error))
    })
    return () => abort.abort()
  }, [endpoint])

  useEffect(() => {
    if (messages.current) messages.current.scrollTop = messages.current.scrollHeight
  }, [entries, waiting])

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const draft = query
    const question = draft.trim()
    if (!question || waiting || entries === null) return
    setQuery("")
    setError("")
    setWaiting(true)
    setActive(null)
    try {
      const entry = await send<ChatEntry>(endpoint, { query: question, document_id: filter || null })
      setEntries(old => [...(old ?? []), entry])
      setActive(entry.citations[0] ?? null)
    } catch (error) {
      setQuery(current => current || draft)
      setError(errorText(error))
    } finally {
      setWaiting(false)
    }
  }

  function documentName(citation: Citation) {
    return citation.document_name || documents.find(document => document.id === citation.document_id)?.name || "Document source"
  }

  return <>
    <Heading title="Ask documents">Search indexed documents and verify answers against their original pages.</Heading>
    <div className="chat-grid">
      <section className="panel chat-panel" aria-label="Document question and answer">
        <div className="chat-toolbar"><MessageSquareText size={17} /><label>Search in
          <select aria-label="Search in" value={filter} onChange={event => { setFilter(event.target.value); setActive(null) }}>
            <option value="">All ready documents</option>
            {ready.map(document => <option key={document.id} value={document.id}>{document.name}</option>)}
          </select>
        </label></div>
        <div className="messages" ref={messages} aria-live="polite">
          {entries === null && !error ? <Loading>Loading conversation…</Loading> : entries?.length === 0 && <Empty title="Ask a question">
            {ready.length ? "Try asking for a supplier, an invoice amount or a specific clause." : "Upload a document and wait for it to be ready, then ask a question here."}
          </Empty>}
          {entries?.map(entry => <article className="exchange" key={entry.id}>
            <p className="question">{entry.query}</p>
            <div className="answer">
              <p>{entry.answer}</p>
              {entry.citations.length > 0 && <div className="citations">{entry.citations.map((citation, index) => <button key={index}
                className="citation" type="button" aria-pressed={active === citation} onClick={() => setActive(citation)}>
                <FileText size={14} /><span>{documentName(citation)} · p. {citation.page}</span><ArrowUpRight size={13} />
              </button>)}</div>}
              <div className="query-metrics">{entry.cache && <span>Cache {entry.cache.toUpperCase()}</span>}{Number.isFinite(entry.milliseconds) && <span>{entry.milliseconds.toLocaleString(undefined, { maximumFractionDigits: 2 })} ms</span>}</div>
            </div>
          </article>)}
          {waiting && <Loading>Searching indexed documents…</Loading>}
        </div>
        <form onSubmit={ask} className="composer">
          {error && <ErrorNotice>{error}</ErrorNotice>}
          <label className="sr-only" htmlFor="question">Your question</label>
          <div className="compose-box">
            <textarea id="question" placeholder="Ask about your documents…" rows={2} required maxLength={800} value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && query.trim()) {
                event.preventDefault()
                event.currentTarget.form?.requestSubmit()
              }
            }} />
            <button className="button primary send-button" aria-label="Send question" disabled={waiting || !query.trim() || entries === null}><ArrowUp size={19} /></button>
          </div>
        </form>
      </section>
      <div className="chat-source">
        {active ? <>
          <PagePreview key={active.document_id + "/" + active.page} url={documentPath(base, active.document_id) + "/pages/" + active.page}
            title={documentName(active)} page={active.page} evidence={active} />
          <section className="panel citation-details">
            {active.context && active.context !== active.text && <><h2>Surrounding context</h2><p>{active.context}</p></>}
            <button type="button" className="text-button" onClick={() => viewSource(active.document_id, active.page)}>Open in extraction inspector <ArrowUpRight size={15} /></button>
          </section>
        </> : <section className="panel source-empty"><Empty title="Source evidence">Choose a citation to open the original page beside the answer.</Empty></section>}
      </div>
    </div>
  </>
}
