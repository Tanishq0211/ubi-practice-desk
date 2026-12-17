import { useEffect, useState, type FormEvent } from "react"
import { UserPlus } from "lucide-react"
import { api, errorText, firmPath, label, send, type Firm, type Member, type Role } from "./api"
import { Empty, ErrorNotice, Heading, Loading } from "./components"

export function Team({ firm, refresh }: { firm: Firm; refresh: () => Promise<void> }) {
  const [members, setMembers] = useState<Member[] | null>(null)
  const [selected, setSelected] = useState<Member | null>(null)
  const [editing, setEditing] = useState(false)
  const [role, setRole] = useState<Role>("accountant")
  const [assignment, setAssignment] = useState<string[]>([])
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState("")
  const path = firmPath(firm) + "/members"

  useEffect(() => {
    const abort = new AbortController()
    api<Member[]>(path, { signal: abort.signal }).then(setMembers).catch(error => {
      if (!abort.signal.aborted) setError(errorText(error))
    })
    return () => abort.abort()
  }, [path])

  function edit(member?: Member) {
    setSelected(member ?? null)
    setRole(member?.role ?? "accountant")
    setAssignment(member?.client_ids ?? [])
    setEditing(true)
    setError("")
  }

  async function update(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault()
    if (!event && (!selected || !window.confirm("Remove " + selected.email + " from this practice?"))) return
    const data = event ? new FormData(event.currentTarget) : null
    setWaiting(true)
    setError("")
    try {
      if (data) await send(path, { email: data.get("email"), role, client_ids: role === "admin" ? [] : assignment }, "PUT")
      else await send(path + "/" + encodeURIComponent(selected!.id), undefined, "DELETE")
      setMembers(await api<Member[]>(path))
      await refresh()
      setEditing(false)
    } catch (error) {
      setError(errorText(error))
    } finally {
      setWaiting(false)
    }
  }

  return <>
    <Heading title="Team & access" action={<button className="button primary" onClick={() => edit()}><UserPlus size={17} />Add member</button>}>Manage who can access this practice and its client workspaces.</Heading>
    {error && <ErrorNotice>{error}</ErrorNotice>}
    {editing && <section className="panel edit-section">
      <h2>{selected ? "Edit member access" : "Add an existing account"}</h2>
      {!selected && <p>Ask the person to create a Practice Desk account first, then enter their email.</p>}
      <form className="stack" onSubmit={update} key={selected?.id ?? "new"}>
        <label>Email address<input name="email" type="email" required defaultValue={selected?.email} readOnly={Boolean(selected)} /></label>
        <label>Role<select name="role" value={role} onChange={event => {
          const next = event.target.value as Role
          setRole(next)
          if (next === "client") setAssignment(old => old.slice(0, 1))
        }}>
          <option value="accountant">Accountant</option><option value="client">Client user</option>
          {(firm.role === "owner" || role === "admin") && <option value="admin">Administrator</option>}
        </select></label>
        {role !== "admin" && <fieldset>
          <legend>{role === "client" ? "Assigned client" : "Assigned clients"}</legend>
          {firm.clients.length ? firm.clients.map(client => <label className="check" key={client.id}>
            <input type={role === "client" ? "radio" : "checkbox"} name="client-assignment" checked={assignment.includes(client.id)} required={role === "client"} onChange={event => {
              const checked = event.target.checked
              setAssignment(old => role === "client" ? [client.id] : checked ? [...old, client.id] : old.filter(id => id !== client.id))
            }} />{client.name}
          </label>) : <p className="muted">Create a client workspace to assign access.</p>}
        </fieldset>}
        <div className="button-row">
          <button className="button primary" disabled={waiting || (role === "client" && !assignment.length)}>{waiting ? "Saving…" : "Save access"}</button>
          <button className="button" type="button" disabled={waiting} onClick={() => { setEditing(false); setError("") }}>Cancel</button>
          {selected && <button className="button danger" type="button" disabled={waiting} onClick={() => void update()}>Remove member</button>}
        </div>
      </form>
    </section>}
    <section className="panel">
      {members === null ? !error && <Loading /> : members.length === 0 ? <Empty title="No practice members">Add a registered Practice Desk user.</Empty>
        : <div className="table-scroll"><table>
          <thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Client workspaces</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{members.map(member => <tr key={member.id}>
            <td><b>{member.name}</b><small>{member.email}</small></td>
            <td>{label(member.role)}</td>
            <td className="muted">{["admin", "owner"].includes(member.role) ? "All client workspaces" : member.client_ids.map(id => firm.clients.find(client => client.id === id)?.name).filter(Boolean).join(", ") || "Unassigned"}</td>
            <td>{member.role !== "owner" && (firm.role === "owner" || member.role !== "admin") && <button className="text-button" onClick={() => edit(member)}>Edit access</button>}</td>
          </tr>)}</tbody>
        </table></div>}
    </section>
  </>
}
