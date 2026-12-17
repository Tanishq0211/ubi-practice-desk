import { useEffect, useState } from "react"
import { ArrowLeft, Download, FileJson, RotateCcw } from "lucide-react"
import { api, documentPath, errorText, label, send, type DocumentEntry, type Evidence, type Extraction } from "./api"
import { Empty, ErrorNotice, Heading, Loading, PagePreview, StatusBadge, typeLabel } from "./components"

function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—"
  if (typeof value === "string") return value || "—"
  if (typeof value === "object") return JSON.stringify(value)
  return String(value)
}

const sections = ["Fields", "Tables", "Transcription", "Notes", "Warnings", "JSON"] as const
type Section = typeof sections[number]

export function Inspector({ base, document, page, onPage, back, refresh, canRetry }: {
  base: string
  document: DocumentEntry
  page: number
  onPage: (page: number) => void
  back: () => void
  refresh: () => Promise<void>
  canRetry: boolean
}) {
  const [result, setResult] = useState<Extraction | null>(null)
  const [section, setSection] = useState<Section>("Fields")
  const [evidence, setEvidence] = useState<Evidence | null>(null)
  const [error, setError] = useState("")
  const [retrying, setRetrying] = useState(false)
  const path = documentPath(base, document.id)
  const validPage = Math.min(Math.max(Number.isInteger(page) ? page : 1, 1), document.page_count || 1)
  const current = result?.pages.find(page => page.page === validPage)

  useEffect(() => {
    if (document.status !== "ready") return
    const abort = new AbortController()
    api<Extraction>(path + "/extraction", { signal: abort.signal }).then(setResult).catch(error => {
      if (!abort.signal.aborted) setError(errorText(error))
    })
    return () => abort.abort()
  }, [path, document.status])

  function focus(source: Evidence | undefined) {
    if (!source) return
    setEvidence(source)
    onPage(source.page)
  }

  async function retry() {
    setRetrying(true)
    setError("")
    try {
      await send(path + "/retry")
      await refresh()
    } catch (error) {
      setError(errorText(error))
    } finally {
      setRetrying(false)
    }
  }

  return <>
    <button className="text-button back-link" onClick={back}><ArrowLeft size={16} />Back to documents</button>
    <Heading title={document.name} action={<div className="button-row">
      <a className="button" href={path + "/original"} download={document.name}><Download size={16} />Original</a>
      {document.status === "ready" && <a className="button primary" href={path + "/extraction"} download={document.name + ".json"}><FileJson size={16} />Export JSON</a>}
    </div>}><StatusBadge status={document.status} /> <span className="metadata">{typeLabel(document.mime)}{document.page_count ? " · " + document.page_count + (document.page_count === 1 ? " page" : " pages") : ""}</span></Heading>
    {error && <ErrorNotice>{error}</ErrorNotice>}
    {document.status === "failed" ? <section className="panel edit-section">
      <h2>Processing failed</h2>
      <p>{document.stage ? "Stage: " + label(document.stage) + " · " : ""}{document.attempts} {document.attempts === 1 ? "attempt" : "attempts"}</p>
      {document.error && <ErrorNotice>{document.error}</ErrorNotice>}
      {canRetry && document.stage !== "validation" && <button className="button" onClick={() => void retry()} disabled={retrying}><RotateCcw size={16} />{retrying ? "Queuing retry…" : "Retry processing"}</button>}
    </section> : document.status !== "ready" ? <section className="panel">
      <Loading>{document.status === "queued" ? "Waiting for a worker…" : (document.stage ? label(document.stage) + " in progress…" : "Processing document…")}</Loading>
    </section> : result ? <div className="inspector-grid">
      <section className="panel extracted">
        <div className="extract-toolbar"><h2>Extraction</h2></div>
        <div className="tab-strip" role="group" aria-label="Extraction view">
          {sections.map(option => <button type="button" key={option} aria-pressed={section === option} onClick={() => setSection(option)}>{option}{option === "Warnings" && result.warnings.length > 0 ? " (" + result.warnings.length + ")" : ""}</button>)}
        </div>
        {section === "Fields" && (Object.keys(result.fields).length
          ? <dl className="fields">{Object.entries(result.fields).map(([field, record]) => <div key={field}>
            <dt>{label(field)}</dt><dd>{valueText(record.value)}{record.evidence && <button className="evidence-link" onClick={() => focus(record.evidence)}>p. {record.evidence.page}</button>}</dd>
          </div>)}</dl>
          : <Empty title="No structured fields">Read the transcription to review the extracted text.</Empty>)}
        {section === "Tables" && (result.tables.length ? <div className="tables">
          {Boolean(result.line_items?.length) && <section>
            <h3>Invoice line items</h3>
            <div className="table-scroll"><table>
              <thead><tr>{["Description", "Quantity", "Unit price", "Amount", "Source"].map(name => <th scope="col" key={name}>{name}</th>)}</tr></thead>
              <tbody>{result.line_items?.map((item, index) => <tr key={index}>
                <td>{item.description}</td><td>{valueText(item.quantity)}</td><td>{valueText(item.unit_price)}</td><td>{valueText(item.amount)}</td>
                <td><button className="evidence-link" onClick={() => focus(item.evidence)}>p. {item.evidence.page}</button></td>
              </tr>)}</tbody>
            </table></div>
          </section>}
          {result.tables.map((table, index) => <section key={index}>
          <h3>Table {index + 1} <span>Page {table.page} · {table.rows.length} rows</span></h3>
          <div className="table-scroll"><table><thead><tr>{table.headers.map((header, index) => <th key={index} scope="col">{header ?? "Column " + (index + 1)}</th>)}<th scope="col">Source</th></tr></thead>
            <tbody>{table.rows.map((row, index) => <tr key={index}>
              {row.cells.map((cell, index) => <td key={index}>{valueText(cell)}</td>)}
              <td>{row.evidence && <button className="evidence-link" onClick={() => focus(row.evidence)}>p. {row.evidence.page}</button>}</td>
            </tr>)}</tbody></table></div>
        </section>)}</div> : <Empty title="No structured tables">No table could be reconstructed for this document.</Empty>)}
        {section === "Transcription" && <div className="transcription">
          <label>Transcription page<select value={validPage} onChange={event => { setEvidence(null); onPage(Number(event.target.value)) }}>{result.pages.map(page => <option value={page.page} key={page.page}>Page {page.page}</option>)}</select></label>
          {current && <><small className="muted">{label(current.method)}</small><pre>{current.text || "No readable text was extracted."}</pre></>}
        </div>}
        {section === "Notes" && (result.notes?.length ? <ul className="warning-list">
          {result.notes.map((note, index) => <li key={index}>{note.text}{note.review && <small> · Review required</small>}<button className="evidence-link" onClick={() => focus(note.evidence)}>p. {note.evidence.page}</button></li>)}
        </ul> : <Empty title="No transcribed notes">Possible unreadable annotations appear under Warnings.</Empty>)}
        {section === "Warnings" && (result.warnings.length ? <ul className="warning-list">
          {result.warnings.map((warning, index) => <li key={index}>{warning.message}{warning.evidence && <button className="evidence-link" onClick={() => focus(warning.evidence)}>p. {warning.evidence.page}</button>}</li>)}
        </ul> : <Empty title="No review warnings">No low-confidence regions or reconciliation issues were flagged.</Empty>)}
        {section === "JSON" && <pre className="json-output">{JSON.stringify(result, null, 2)}</pre>}
      </section>
      <PagePreview key={path + "/pages/" + validPage} url={path + "/pages/" + validPage} title={document.name} page={validPage}
        pages={document.page_count} evidence={evidence} onPage={next => { setEvidence(null); onPage(next) }} />
    </div> : !error && <section className="panel"><Loading>Loading extraction…</Loading></section>}
  </>
}
