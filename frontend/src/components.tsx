import { useEffect, useState, type ReactNode } from "react"
import {
  AlertCircle, ArrowUpRight, BookOpen, ChevronLeft, ChevronRight,
  FileText, LoaderCircle, ScanLine,
} from "lucide-react"
import { type DocumentEntry, type Evidence, type Status, label } from "./api"

export function Brand() {
  return <div className="brand"><span className="brand-mark"><ScanLine size={18} strokeWidth={2.2} /></span><span>Practice Desk</span></div>
}

export function ErrorNotice({ children }: { children: ReactNode }) {
  return <div className="notice error" role="alert"><AlertCircle size={17} /><span>{children}</span></div>
}

export function Loading({ children = "Loading…" }: { children?: ReactNode }) {
  return <div className="loading" role="status"><LoaderCircle size={17} className="spinner" />{children}</div>
}

export function Empty({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <div className="empty">
    <span className="empty-icon"><BookOpen size={21} /></span>
    <h3>{title}</h3>
    <div>{children}</div>
    {action}
  </div>
}

export function StatusBadge({ status }: { status: Status }) {
  return <span className={"status " + status}><span aria-hidden="true" />{label(status)}</span>
}

export function Heading({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="heading">
    <div><h1>{title}</h1>{children && <p>{children}</p>}</div>
    {action}
  </div>
}

export function typeLabel(mime: string) {
  return mime.includes("pdf") ? "PDF" : mime.includes("png") ? "PNG" : "JPEG"
}

export function dateLabel(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date)
}

export function DocumentTable({ documents, open, showStage = false }: {
  documents: DocumentEntry[]
  open: (document: DocumentEntry) => void
  showStage?: boolean
}) {
  return <div className="table-scroll">
    <table className="document-table">
      <thead><tr>
        <th scope="col">Document</th><th scope="col">Status</th>
        <th scope="col">{showStage ? "Processing stage" : "Uploaded"}</th><th scope="col"><span className="sr-only">Inspect</span></th>
      </tr></thead>
      <tbody>{documents.map(document => <tr key={document.id}>
        <td><button className="document-link" onClick={() => open(document)}>
          <span className="file-icon"><FileText size={19} /></span>
          <span><b>{document.name}</b><small>{typeLabel(document.mime)}{document.page_count ? " · " + document.page_count + (document.page_count === 1 ? " page" : " pages") : ""}</small></span>
        </button></td>
        <td><StatusBadge status={document.status} /></td>
        <td className="muted">{showStage
          ? <>{document.stage ? label(document.stage) : "—"}{document.error && <small className="stage-error">{document.error}</small>}</>
          : dateLabel(document.created_at)}</td>
        <td className="table-action"><button className="icon-button quiet" aria-label={"Inspect " + document.name} onClick={() => open(document)}><ArrowUpRight size={17} /></button></td>
      </tr>)}</tbody>
    </table>
  </div>
}

export function PagePreview({ url, title, page, pages, evidence, onPage }: {
  url: string
  title: string
  page: number
  pages?: number | null
  evidence?: Evidence | null
  onPage?: (page: number) => void
}) {
  const [loadedUrl, setLoadedUrl] = useState("")
  const [failedUrl, setFailedUrl] = useState("")
  const [objectUrl, setObjectUrl] = useState("")

  useEffect(() => {
    const abort = new AbortController()
    let preview = ""
    fetch(url, { signal: abort.signal }).then(response => {
      if (!response.ok) throw new Error("Preview unavailable.")
      return response.blob()
    }).then(image => {
      if (abort.signal.aborted) return
      preview = URL.createObjectURL(image)
      setObjectUrl(preview)
      setLoadedUrl(url)
      setFailedUrl("")
    }).catch(() => {
      if (!abort.signal.aborted) setFailedUrl(url)
    })
    return () => {
      abort.abort()
      if (preview) URL.revokeObjectURL(preview)
    }
  }, [url])

  const box = evidence?.page === page ? evidence.bbox : null
  return <section className="panel preview" aria-label="Original source page">
    <div className="preview-toolbar">
      <div className="preview-name"><FileText size={16} /><b>{title}</b></div>
      <div className="pagination">
        {onPage && <button className="icon-button" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={16} /></button>}
        <span>Page {page}{pages ? " of " + pages : ""}</span>
        {onPage && <button className="icon-button" aria-label="Next page" disabled={pages == null || page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={16} /></button>}
      </div>
    </div>
    <div className="preview-canvas">
      {failedUrl === url ? <ErrorNotice>Could not open this source page.</ErrorNotice>
        : loadedUrl === url ? <div className="page-sheet">
          <img src={objectUrl} alt={title + ", page " + page} />
          {box && <span className="evidence-highlight" role="img" aria-label="Highlighted evidence" style={{
            left: 100 * box[0] + "%", top: 100 * box[1] + "%",
            width: 100 * (box[2] - box[0]) + "%", height: 100 * (box[3] - box[1]) + "%",
          }} />}
        </div> : <Loading>Rendering source page…</Loading>}
    </div>
    {evidence?.page === page && <div className="preview-excerpt">
      <b>{evidence.text ? "Source passage" : "Source region"}</b>
      {evidence.text && <p>{evidence.text}</p>}
      {evidence.method && <small className="muted">{label(evidence.method)}{evidence.confidence === undefined ? "" : " · Confidence " + evidence.confidence + "%"}</small>}
    </div>}
  </section>
}
