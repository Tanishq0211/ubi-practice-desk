import { useEffect, useRef, useState, type DragEvent } from "react"
import { Activity, Clock3, FileCheck2, FileText, Plus, RotateCw, Search, Upload, X } from "lucide-react"
import { api, clientPath, errorText, type Client, type DocumentEntry, type Firm, type Status } from "./api"
import { DocumentTable, Empty, ErrorNotice, Heading, Loading } from "./components"
import { Inspector } from "./inspector"
import { Chat } from "./chat"
import { go, type Route } from "./route"

const filters = [
  { value: "all", label: "All files" },
  { value: "ready", label: "Ready" },
  { value: "queued", label: "Queued" },
  { value: "processing", label: "Processing" },
  { value: "failed", label: "Failed" },
] as const

export function Workspace({ firm, client, route }: { firm: Firm; client: Client; route: Route }) {
  const [documents, setDocuments] = useState<DocumentEntry[] | null>(null)
  const [error, setError] = useState("")
  const [search, setSearch] = useState("")
  const [status, setStatus] = useState<Status | "all">("all")
  const [uploadVisible, setUploadVisible] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadNotice, setUploadNotice] = useState("")
  const [uploadErrors, setUploadErrors] = useState<string[]>([])
  const [dragging, setDragging] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const base = clientPath(firm, client)
  const docsPath = base + "/documents"
  const currentView = route.view ?? "overview"
  const canRetry = firm.role !== "client"

  function navigate(view: string, doc?: string, page?: number) {
    go({ firm: firm.id, client: client.id, view, doc, page: page?.toString() })
  }

  async function load(signal?: AbortSignal) {
    try {
      const entries = await api<DocumentEntry[]>(docsPath, { signal })
      if (!signal?.aborted) {
        setDocuments(entries)
        setError("")
      }
    } catch (error) {
      if (!signal?.aborted) {
        setDocuments(null)
        setError(errorText(error))
      }
    }
  }

  useEffect(() => {
    const abort = new AbortController()
    let pending = false
    async function poll() {
      if (pending || document.hidden) return
      pending = true
      try {
        await load(abort.signal)
      } finally {
        pending = false
      }
    }
    void poll()
    const timer = setInterval(() => void poll(), 2500)
    document.addEventListener("visibilitychange", poll)
    return () => {
      abort.abort()
      clearInterval(timer)
      document.removeEventListener("visibilitychange", poll)
    }
  }, [docsPath])

  async function upload(files: FileList | null) {
    if (!files?.length || uploading) return
    setUploading(true)
    setUploadNotice("")
    setUploadErrors([])
    let accepted = 0
    let duplicates = 0
    const errors: string[] = []
    try {
      for (const file of Array.from(files)) {
        const form = new FormData()
        form.append("file", file)
        try {
          const uploaded = await api<DocumentEntry>(docsPath, { method: "POST", body: form })
          if (uploaded.duplicate) duplicates++
          else accepted++
        } catch (error) {
          errors.push(file.name + " — " + errorText(error))
        }
      }
      await load()
      if (accepted || duplicates) {
        const notices = []
        if (accepted) notices.push(accepted + (accepted === 1 ? " file received" : " files received"))
        if (duplicates) notices.push(duplicates + (duplicates === 1 ? " duplicate reused" : " duplicates reused"))
        setUploadNotice(notices.join(" · "))
      }
      setUploadErrors(errors)
    } finally {
      setUploading(false)
      if (fileInput.current) fileInput.current.value = ""
    }
  }

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    void upload(event.dataTransfer.files)
  }

  function open(document: DocumentEntry) {
    navigate("document", document.id, 1)
  }

  function openUploader() {
    setUploadVisible(true)
    navigate("documents")
  }

  const uploadButton = <button className="button primary" onClick={openUploader}><Plus size={18} />Upload files</button>
  const notices = <>
    {error && <ErrorNotice>{error} <button className="text-button" onClick={() => void load()}>Refresh</button></ErrorNotice>}
    {uploadNotice && <div className="notice success" role="status"><FileCheck2 size={17} />{uploadNotice}</div>}
    {uploadErrors.map((message, index) => <ErrorNotice key={index}>{message}</ErrorNotice>)}
  </>

  if (currentView === "chat") return <Chat base={base} documents={documents ?? []} viewSource={(id, page) => navigate("document", id, page)} />

  if (currentView === "document") {
    const selected = documents?.find(document => document.id === route.doc)
    if (selected) return <Inspector key={selected.id} base={base} document={selected} page={Number(route.page) || 1}
      onPage={page => navigate("document", selected.id, page)} back={() => navigate("documents")} refresh={load} canRetry={canRetry} />
    return <>{notices}<section className="panel">{documents || error ? <Empty title="Document unavailable" action={<button className="button" onClick={() => navigate("documents")}>Return to documents</button>}>This document may be outside your workspace access.</Empty> : <Loading />}</section></>
  }

  const waiting = documents === null && !error
  const counts = {
    ready: documents?.filter(document => document.status === "ready").length ?? 0,
    processing: documents?.filter(document => document.status === "processing" || document.status === "queued").length ?? 0,
    failed: documents?.filter(document => document.status === "failed").length ?? 0,
  }

  if (currentView === "overview") return <>
    <Heading title="Workspace overview" action={uploadButton}>Document and processing activity for {client.name}.</Heading>
    {notices}
    {waiting ? <div className="panel"><Loading /></div> : documents && <>
      <div className="metrics">
        {[
          { text: "Documents", total: documents.length, Icon: FileText },
          { text: "Ready to search", total: counts.ready, Icon: FileCheck2 },
          { text: "Queued or processing", total: counts.processing, Icon: Clock3 },
          { text: "Failed", total: counts.failed, Icon: Activity },
        ].map(({ text, total, Icon }) => <section className="panel metric" key={text}><div><Icon size={17} />{text}</div><b>{total}</b></section>)}
      </div>
      <section className="panel">
        <div className="panel-heading"><h2>Recent documents</h2><button className="text-button" onClick={() => navigate("documents")}>View all documents</button></div>
        {documents.length ? <DocumentTable documents={documents.slice(0, 6)} open={open} /> : <Empty title="No documents yet" action={uploadButton}>Upload an invoice, agreement or scan to get started.</Empty>}
      </section>
    </>}
  </>

  if (currentView === "activity") return <>
    <Heading title="Processing activity" action={<button className="button" onClick={() => void load()}><RotateCw size={16} />Refresh</button>}>Track extraction, indexing and upload failures.</Heading>
    {notices}
    <section className="panel">{waiting ? <Loading /> : documents && (documents.length
      ? <DocumentTable documents={documents} open={open} showStage />
      : <Empty title="No processing activity" action={uploadButton}>Uploaded files will appear here.</Empty>)}</section>
  </>

  const matches = documents?.filter(document => (status === "all" || document.status === status)
    && document.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))

  return <>
    <Heading title="Document library" action={uploadButton}>Upload files, track their progress and inspect extracted evidence.</Heading>
    {notices}
    <input hidden ref={fileInput} type="file" aria-label="Files to upload" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" multiple onChange={event => void upload(event.target.files)} />
    {(uploadVisible || documents?.length === 0) && <div
      className={"upload-zone" + (dragging ? " dragging" : "")}
      onDragOver={event => { event.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={drop}
    >
      <span className="empty-icon"><Upload size={20} /></span>
      <div><b>{uploading ? "Uploading files…" : "Drag and drop files here"}</b><p>PDF, PNG and JPEG up to 4 MiB per file. You can upload multiple files at once.</p></div>
      <button type="button" className="button" disabled={uploading} onClick={() => fileInput.current?.click()}>Browse files</button>
      {uploadVisible && Boolean(documents?.length) && <button className="icon-button quiet" onClick={() => setUploadVisible(false)} aria-label="Close uploader"><X size={17} /></button>}
    </div>}
    <section className="panel">
      <div className="library-toolbar">
        <div className="segmented" role="group" aria-label="Filter by status">{filters.map(filter => <button key={filter.value} type="button" aria-pressed={status === filter.value} onClick={() => setStatus(filter.value)}>{filter.label}</button>)}</div>
        <label className="search"><Search size={16} /><input aria-label="Filter documents by name" placeholder="Find by filename…" value={search} onChange={event => setSearch(event.target.value)} /></label>
      </div>
      {waiting ? <Loading /> : matches && (matches.length
        ? <DocumentTable documents={matches} open={open} />
        : <Empty title={documents?.length ? "No matching files" : "Your library is empty"}>{documents?.length ? "Try a different filename or status." : "Files appear here as soon as they are queued."}</Empty>)}
    </section>
  </>
}
