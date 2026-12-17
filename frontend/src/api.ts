export type Role = "owner" | "admin" | "accountant" | "client"
export type Client = { id: string; name: string }
export type Firm = { id: string; name: string; role: Role; clients: Client[] }
export type Identity = { id: string; name: string; email: string; firms: Firm[] }
export type Member = { id: string; name: string; email: string; role: Role; client_ids: string[] }
export type Status = "queued" | "processing" | "ready" | "failed"
export type DocumentEntry = {
  id: string
  name: string
  mime: string
  status: Status
  stage: string | null
  error: string | null
  attempts: number
  created_at: string
  page_count: number | null
  duplicate?: boolean
}
export type Evidence = {
  document_id: string
  page: number
  text: string
  method?: string
  confidence?: number
  bbox?: [number, number, number, number] | null
}
export type Citation = Evidence & { document_name: string; context?: string; kind?: string }
export type ChatEntry = {
  id: string
  query: string
  answer: string
  citations: Citation[]
  cache: string
  milliseconds: number
  document_id: string | null
}
export type Extraction = {
  document_id: string
  pages: { page: number; text: string; method: string }[]
  fields: Record<string, { value: unknown; evidence: Evidence }>
  tables: { page: number; headers: (string | null)[]; rows: { cells: unknown[]; evidence: Evidence }[] }[]
  notes?: { text: string; review: boolean; evidence: Evidence }[]
  line_items?: {
    description: string
    quantity: string | null
    unit_price: string | null
    amount: string | null
    evidence: Evidence
  }[]
  warnings: { message: string; evidence?: Evidence }[]
}

export class HttpError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const details = body?.detail
    const message = typeof details === "string" ? details : Array.isArray(details)
      ? details.map((item: { msg?: string }) => item.msg || "Invalid field.").join(" ")
      : "Request failed (" + response.status + ")."
    if (response.status === 401 && !["/api/login", "/api/signup", "/api/me"].includes(path)) {
      window.dispatchEvent(new Event("session-expired"))
    }
    throw new HttpError(response.status, message)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function send<T>(path: string, body?: unknown, method = "POST"): Promise<T> {
  return api<T>(path, body === undefined ? { method } : {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
}

export const firmPath = (firm: Firm) => "/api/firms/" + encodeURIComponent(firm.id)
export const clientPath = (firm: Firm, client: Client) => firmPath(firm) + "/clients/" + encodeURIComponent(client.id)
export const documentPath = (clientApi: string, id: string) => clientApi + "/documents/" + encodeURIComponent(id)
export const errorText = (error: unknown) => error instanceof Error ? error.message : "Something went wrong."
export const label = (value: string) => value.replaceAll("_", " ").replace(/^./, char => char.toUpperCase())
