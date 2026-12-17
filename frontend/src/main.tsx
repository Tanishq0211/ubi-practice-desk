import { StrictMode, useEffect, useState, type FormEvent } from "react"
import { createRoot } from "react-dom/client"
import {
  Activity, Building2, ChevronRight, FileText, FolderOpen, LayoutDashboard,
  LockKeyhole, LogOut, MessageSquareText, Plus, Users,
} from "lucide-react"
import { api, errorText, firmPath, HttpError, label, send, type Firm, type Identity } from "./api"
import { Brand, Empty, ErrorNotice, Loading } from "./components"
import { go, readRoute, routeLink } from "./route"
import { Team } from "./team"
import { Workspace } from "./workspace"
import "./styles.css"

function SignIn({ onAuth }: { onAuth: () => Promise<void> }) {
  const [signup, setSignup] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState("")

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setWaiting(true)
    setError("")
    const form = new FormData(event.currentTarget)
    const credentials = { email: form.get("email"), password: form.get("password") }
    try {
      await send(signup ? "/api/signup" : "/api/login", signup ? { ...credentials, name: form.get("name") } : credentials)
      await onAuth()
    } catch (error) {
      setError(errorText(error))
    } finally {
      setWaiting(false)
    }
  }

  return <main className="auth-layout">
    <div className="auth-brand"><Brand /></div>
    <section className="auth-card panel">
      <span className="auth-icon"><LockKeyhole size={22} /></span>
      <h1>{signup ? "Create your account" : "Sign in to Practice Desk"}</h1>
      <p>{signup ? "Set up a practice or join through a practice administrator." : "Open your practice and its client workspaces."}</p>
      <form onSubmit={submit} className="stack">
        {signup && <label>Full name<input name="name" autoComplete="name" required maxLength={100} /></label>}
        <label>Email address<input name="email" type="email" autoComplete="email" required /></label>
        <label>Password<input name="password" type="password" autoComplete={signup ? "new-password" : "current-password"} minLength={signup ? 12 : 1} maxLength={128} required /></label>
        {error && <ErrorNotice>{error}</ErrorNotice>}
        <button className="button primary" disabled={waiting}>{waiting ? "Please wait…" : signup ? "Create account" : "Sign in"}</button>
      </form>
      <div className="auth-switch">{signup ? "Already have an account?" : "New to Practice Desk?"} <button className="text-button" onClick={() => { setError(""); setSignup(!signup) }}>{signup ? "Sign in" : "Create an account"}</button></div>
    </section>
  </main>
}

function CreateSpace({ firm, createFirm, refresh }: { firm?: Firm; createFirm: boolean; refresh: () => Promise<void> }) {
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState("")
  const title = createFirm ? "Create a practice" : "Create a client workspace"

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = String(new FormData(event.currentTarget).get("name") ?? "").trim()
    if (!name || (!createFirm && !firm)) return
    setWaiting(true)
    setError("")
    try {
      const target = createFirm ? "/api/firms" : firmPath(firm!) + "/clients"
      const created = await send<{ id: string }>(target, { name })
      await refresh()
      go(createFirm ? { firm: created.id } : { firm: firm!.id, client: created.id, view: "documents" })
    } catch (error) {
      setError(errorText(error))
    } finally {
      setWaiting(false)
    }
  }

  return <section className="panel setup-box">
    <span className="auth-icon">{createFirm ? <Building2 size={22} /> : <FolderOpen size={22} />}</span>
    <h1>{title}</h1>
    <p>{createFirm ? "A practice can be a solo business or a team. Add client workspaces after setup." : "Create a separate place for this client's documents and conversations."}</p>
    <form onSubmit={submit} className="stack">
      <label>{createFirm ? "Practice name" : "Client name"}<input name="name" required maxLength={100} /></label>
      {error && <ErrorNotice>{error}</ErrorNotice>}
      <div className="button-row">
        <button className="button primary" disabled={waiting}><Plus size={16} />{waiting ? "Creating…" : title}</button>
        {firm && <button type="button" className="button" onClick={() => go({ firm: firm.id })}>Cancel</button>}
      </div>
    </form>
  </section>
}

const nav = [
  { view: "overview", text: "Overview", Icon: LayoutDashboard },
  { view: "documents", text: "Documents", Icon: FileText },
  { view: "chat", text: "Ask documents", Icon: MessageSquareText },
  { view: "activity", text: "Processing activity", Icon: Activity },
]

function App() {
  const [person, setPerson] = useState<Identity | null>(null)
  const [booting, setBooting] = useState(true)
  const [bootstrapError, setBootstrapError] = useState("")
  const [sessionError, setSessionError] = useState("")
  const [route, setRoute] = useState(readRoute)

  async function refresh() {
    setPerson(await api<Identity>("/api/me"))
  }

  async function boot() {
    setBooting(true)
    setBootstrapError("")
    try {
      await refresh()
    } catch (error) {
      if (!(error instanceof HttpError && error.status === 401)) setBootstrapError(errorText(error))
    } finally {
      setBooting(false)
    }
  }

  useEffect(() => {
    void boot()
    const sync = () => setRoute(readRoute())
    const expired = () => setPerson(null)
    addEventListener("hashchange", sync)
    addEventListener("session-expired", expired)
    return () => {
      removeEventListener("hashchange", sync)
      removeEventListener("session-expired", expired)
    }
  }, [])

  async function logout() {
    try {
      await send("/api/logout")
      go({})
      setPerson(null)
    } catch (error) {
      setSessionError(errorText(error))
    }
  }

  if (booting) return <main className="auth-layout"><Loading>Opening Practice Desk…</Loading></main>
  if (bootstrapError) return <main className="auth-layout"><section className="auth-card panel stack"><ErrorNotice>{bootstrapError}</ErrorNotice><button className="button" onClick={() => void boot()}>Try again</button></section></main>
  if (!person) return <SignIn onAuth={refresh} />

  const firm = route.firm ? person.firms.find(firm => firm.id === route.firm) : person.firms[0]
  const client = route.client ? firm?.clients.find(client => client.id === route.client) : firm?.clients[0]
  const denied = Boolean((route.firm && !firm) || (route.client && !client))
  const manage = firm?.role === "admin" || firm?.role === "owner"
  const view = route.view || "overview"
  const scope = { firm: firm?.id, client: client?.id }
  const identity = person.name || person.email

  return <div className="shell">
    <a href="#main" className="skip-link" onClick={event => { event.preventDefault(); document.getElementById("main")?.focus() }}>Skip to content</a>
    <aside className="sidebar">
      <Brand />
      <div className="scope-pickers">
        <label>Practice
          <select aria-label="Active practice" value={firm?.id ?? ""} onChange={event => go({ firm: event.target.value })}>
            {!firm && <option value="">Select a practice</option>}
            {person.firms.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        {firm && <label>Client workspace
          <select aria-label="Active client workspace" value={client?.id ?? ""} onChange={event => go({ firm: firm.id, client: event.target.value, view: "documents" })}>
            {!client && <option value="">Select a client</option>}
            {firm.clients.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>}
      </div>
      <nav className="navigation" aria-label="Practice Desk">
        {client && nav.map(({ view: itemView, text, Icon }) => {
          const active = view === itemView || (view === "document" && itemView === "documents")
          return <a key={itemView} href={routeLink({ ...scope, view: itemView })} aria-current={active ? "page" : undefined}><Icon size={17} />{text}</a>
        })}
        {manage && <a href={routeLink({ ...scope, view: "team" })} aria-current={view === "team" ? "page" : undefined}><Users size={17} />Team & access</a>}
      </nav>
      <div className="sidebar-tail">
        {manage && <button className="text-button" onClick={() => go({ ...scope, view: "new-client" })}><Plus size={16} />New client</button>}
        <button className="text-button" onClick={() => go({ ...scope, view: "new-firm" })}><Plus size={16} />New practice</button>
        <div className="identity"><span className="avatar">{identity.trim().slice(0, 2).toUpperCase()}</span><span><b>{identity}</b><small>{firm ? label(firm.role) : "Account"}</small></span><button className="icon-button quiet" onClick={() => void logout()} aria-label="Sign out" title="Sign out"><LogOut size={17} /></button></div>
      </div>
    </aside>
    <div className="main-column">
      <header className="scope-bar">
        <Building2 size={16} /> <span>{firm?.name ?? "Practices"}</span>
        {client && <><ChevronRight size={15} /><strong>{client.name}</strong></>}
      </header>
      <main className="main-content" id="main" tabIndex={-1}>
        {sessionError && <ErrorNotice>{sessionError}</ErrorNotice>}
        {denied ? <section className="panel"><Empty title="Workspace unavailable" action={<button className="button" onClick={() => go({})}>Open my practice</button>}>Your account does not have access to this workspace.</Empty></section>
          : view === "new-firm" || !firm ? <CreateSpace key="new-firm" firm={firm} createFirm refresh={refresh} />
          : view === "new-client" && manage ? <CreateSpace key={firm.id} firm={firm} createFirm={false} refresh={refresh} />
          : view === "team" && manage ? <Team key={firm.id} firm={firm} refresh={refresh} />
          : client ? <Workspace key={firm.id + "/" + client.id} firm={firm} client={client} route={route} />
          : <section className="panel"><Empty title="No client workspaces" action={manage && <button className="button primary" onClick={() => go({ firm: firm.id, view: "new-client" })}><Plus size={16} />Create client workspace</button>}>{manage ? "Add your first client to start processing documents." : "A practice administrator can assign a client workspace to you."}</Empty></section>}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>)
