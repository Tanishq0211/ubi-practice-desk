# Practice Desk low-level design

## Data model

```mermaid
erDiagram
  USERS ||--o{ SESSIONS : signs_in
  USERS ||--o{ FIRMS_USERS : belongs_to
  FIRMS ||--o{ FIRMS_USERS : grants_role
  FIRMS ||--o{ CLIENTS : owns
  FIRMS_USERS ||--o{ CLIENTS_USERS : assigns
  CLIENTS ||--o{ CLIENTS_USERS : scopes
  CLIENTS ||--o{ DOCUMENTS : owns
  DOCUMENTS ||--o{ CHUNKS : publishes
  CLIENTS ||--o{ CONVERSATIONS : scopes
  USERS ||--o{ CONVERSATIONS : authors
```

The schema is created by [the initial migration](../backend/migrations/001_initial.sql). `users.email` is normalized and unique. `sessions` stores a SHA-256 digest of the random cookie and an expiry. Firm membership has key `(firm_id,user_id)`. Workspace keys and assignments include both firm and client IDs. Documents carry `(firm_id,client_id,sha256)` uniqueness and an independent ID for URLs. The same composite tenant key restricts chunk and optional conversation document foreign keys. Chat history is also keyed by requesting user. `rate_limits` stores fixed-window request counters. A GIN index supports chunk lookup. B-tree indexes serve workspace listing, history and the eligible or leased job scans.

## Access and sessions

| Operation | Owner | Administrator | Accountant | Client contact |
| --- | --- | --- | --- | --- |
| Create client in the firm | Yes | Yes | No | No |
| View and manage firm roster | Yes | Yes, lower roles only for changes | No | No |
| Add or remove administrators | Yes | No | No | No |
| List/view/download/upload/ask | All firm workspaces | All firm workspaces | Assigned only | Individually assigned client only |
| Retry processing failures | Yes | Yes | Assigned only | No |

The password hash is Argon2id. The 12-hour session cookie is HttpOnly and SameSite Lax. Use `COOKIE_SECURE=1` for HTTPS and `APP_ORIGINS` for an exact frontend allowlist. The browser uses relative same-origin requests. Request rate counters include source address and login email hash or authenticated actor. Logout deletes the server-side session. Owners add already registered accounts after verifying identity by their own process. The prototype has no outbound invitation email or email proof-of-control flow. Authorization uses explicit, parameterized joins through the active firm and client on every resource request. A denied workspace responds like an unknown workspace. Hosted private Storage is accessed server-side and originals are served as attachments. Preview renders a sanitized PNG and validates that the original document is Ready in that workspace. API responses are private and non-cacheable at the browser/CDN boundary.

## API contract

FastAPI exposes [OpenAPI](http://127.0.0.1:8000/api/openapi.json) and an interactive [API explorer](http://127.0.0.1:8000/api/docs) when running locally. Variables in paths are opaque IDs.

| Request | Successful result |
| --- | --- |
| `POST /api/signup` with `{email,password,name}` | `201`, sets session and returns the user |
| `POST /api/login`, `POST /api/logout`, `GET /api/me` | Session lifecycle and authorized firms with nested clients |
| `POST /api/firms`, `POST /api/firms/{firm}/clients` with `{name}` | `201`, returns practice or workspace |
| `GET/PUT /api/firms/{firm}/members` | List or upsert an existing user with `{email,role,client_ids}` |
| `DELETE /api/firms/{firm}/members/{member}` | Remove membership and client assignments |
| `GET {workspace}/documents`, `GET {document}` | Status and summary for authorized documents |
| `POST {workspace}/documents` multipart `file` | `202` with `id,name,status,stage,attempts,duplicate`, plus metadata |
| `GET {document}/extraction` | Ready JSON export with source evidence |
| `GET {document}/original`, `GET {document}/pages/{page}` | Private attachment or evidence PNG |
| `POST {document}/retry` | Failed retryable operation requeued, identity and role verified |
| `GET {workspace}/chat` | Latest 50 turns for this user and workspace |
| `POST {workspace}/chat` with `{query,document_id?}` | `answer`, `citations`, `cache`, `milliseconds`, and turn metadata |
| `GET /healthz` | Database and schema connectivity |

`{workspace}` is `/api/firms/{firm}/clients/{client}`. `{document}` appends `/documents/{id}`. Authentication/authorization errors use `401`, `403` or `404`. `409` covers conflicting state, limits and duplicate names. An exact-byte duplicate is a successful `202` with `duplicate: true`. The API returns `413` for excess size, `415` for unknown signatures, `422` for invalid input, `429` after a rate limit and `503` for Storage access failure. Error bodies contain `{ "detail": "message" }`.

## Processing lifecycle and transactions

```mermaid
stateDiagram-v2
  [*] --> Queued
  Queued --> Processing: due lease claimed
  Processing --> Ready: atomic publish and index-version increment
  Processing --> Queued: transient failure or expired lease with budget
  Processing --> Failed: permanent validation error or retry budget exhausted
  Failed --> Queued: authorized manual retry of a processing failure
```

```mermaid
sequenceDiagram
  actor U as User
  participant A as API
  participant P as PostgreSQL
  participant S as Private storage
  participant W as Worker
  U->>A: Upload multipart file
  A->>P: Check identity, firm, client, lock workspace
  A->>A: Validate signature and hash exact bytes
  A->>S: Store original when external storage is configured
  A->>P: Commit queued document
  A-->>U: 202 and stable ID
  W->>P: Claim lease and update stages
  W->>S: Read original if externally stored
  U->>A: Query already Ready evidence
  A->>P: Check scope and Ready state
  W->>W: Native extraction, OCR as needed, structured parsing
  W->>P: Commit chunks, export, Ready, index_version together
  U->>A: Ask same question again
  A->>P: New version and now searchable evidence
```

Concurrent workspace uploads serialize on the workspace row, check the digest and enforce caps before storage. PostgreSQL also rejects duplicate digests. Cloud writes use a content-addressed private object key under the workspace. If object creation succeeds before the DB transaction fails, a retry can reuse the private key. An abandoned orphan needs an operator reconciliation process. DB-stored development bytes and metadata commit together. No OCR is run in the request path. The worker leases one job per firm and updates a stage (`storage`, `validation`, `extraction`, `ocr`, `structured_parsing`, `indexing`, `finalization`). `FOR UPDATE SKIP LOCKED`, the lease token and the workspace version prevent duplicate publication or stale retries. No state is visible between deleting provisional chunks and committing the new index. The first failed write attempt in the integration test is injected after chunk insertion. Its transaction rolls back and the actual parser and database are used again on retry.

## Extraction and citation schema

The export includes `document_id`, `document_kind`, `pages`, `fields`, `tables`, `line_items`, `notes`, and `warnings`. Page entries have a `page`, an extraction `method`, and a reading-order `text`. Each field has `value` and `evidence`. Table rows carry `cells` in header order and their source evidence. Amounts use decimal strings. Missing numeric cells remain null. Subtotal, displayed and computed totals remain separate. Source URL pattern is the document page endpoint for the 1-based page number.

```json
{
  "fields": {
    "displayed_total": {
      "value": "590.00",
      "evidence": {
        "document_id": "example-id",
        "page": 1,
        "bbox": [0.63, 0.49, 0.85, 0.52],
        "text": "Displayed total: INR 590.00",
        "method": "native"
      }
    }
  }
}
```

Coordinates are top-left-origin fractions `[x0,y0,x1,y1]` of the rendered original page. Rotated scan evidence is mapped back to the original display orientation. The UI projects the box as percentages over a same-origin page PNG. Section/paragraph chunks cite their original text and a parent heading. Handwritten suggestions retain their own crop and review flag. Very uncertain regions can be excluded from search and left in the inspector for verification.

## Retrieval and cache

The authorized Ready scope is enforced inside PostgreSQL before results leave the query. Query terms use bounded domain expansion. PostgreSQL FTS produces at most 48 matches per document, 420 overall, and a scoped supplement of up to 1,600 structured rows supports exact entity linking. The ranker prefers discrete clauses, fields, and table rows with role matches, identifiers and parent headings. A manufacturer's registration ID requires an exact name bridge from the bill to the registration. Citations are built from selected stored passages, with no generated or arbitrary targets. Similar rules are shown together when applicable distinctions can be sourced. With inadequate evidence it says `Not found in the indexed documents.`

The in-process LRU holds 256 results for four minutes. The key includes normalized query, firm, client, user, role, Ready document filter, workspace index version and retrieval code version. Each request reauthorizes the client before a cache lookup. A publish increments the index version within the same transaction and causes a miss against the new index. Revocation denies requests before reuse and role or client changes create distinct keys. Each turn is independently scoped and contains no implicit history in retrieval. If a conversational rewrite model is added it will need a context digest and a model/version key. Database document removal or reindexing would require the same index-version bump. The prototype serves append-only document history and exposes no document deletion endpoint.
