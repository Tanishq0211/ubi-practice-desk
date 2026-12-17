# Practice Desk high-level design

## Prototype and trust boundaries

```mermaid
flowchart LR
  U[Browser and scoped workspace UI] -->|HTTPS, session cookie| V[Vercel static app and same-origin API rewrite]
  V --> A[Railway FastAPI]
  A -->|Session, role, firm and client checks| P[(Supabase PostgreSQL)]
  A -->|Scoped originals and evidence pages| S[(Private Supabase Storage bucket)]
  W[Railway worker] -->|Claim, heartbeat, publish transaction| P
  W -->|Fetch bounded original| S
  W --> E[Isolated extraction process: PyMuPDF and Tesseract]
  E -. opt-in approved ink crops .-> G[Gemini API]
  A --> Q[Bounded ranked retrieval and scoped TTL cache]
  Q -->|Firm and client filtered Ready chunks| P
```

Locally, the built React UI is served through FastAPI. Local PostgreSQL stores original bytes when there is no Supabase Storage configuration. In cloud configuration, only the database and private bucket persist data. API and worker containers require no mounted disk. The two execution paths share extraction, job state, search and authorization code. Cloud services have deployment manifests and a runbook. Their live operation still requires verification.

A practice is the tenant. An owner or administrator can access its workspaces. An accountant requires a client assignment, and a client contact has exactly one assignment in a firm. Users can belong to multiple practices through explicit assignment. Signup creates a user record only. Browsers never connect to PostgreSQL or Storage. Within the API, every sensitive handler checks the session, workspace and concrete resource. The database enforces composite relationships that prevent a document or chunk from being joined to another tenant's workspace. Practice Desk tables live in a non-exposed schema with `PUBLIC` privileges revoked. End-user authorization lives in the API.

## Upload, extraction, and retrieval

PostgreSQL acknowledges a queued document after a bounded original has been accepted. A checksum distinguishes exact bytes within a workspace. The API then returns without waiting for transcription. The worker claims a lease, loads the original, and isolates parser work in a child process. It uses native block and word geometry for selectable text and confidence-aware CPU OCR for scans. Native and detected scan tables retain row and page structure. Monetary reconciliation uses decimal strings and points back to displayed values. The worker publishes extraction and search chunks in one transaction. Ready documents remain available during other jobs, including work from other firms.

Search uses a PostgreSQL GIN index over source text and a lower-weight parent context, then reranks a bounded shortlist with structural and lexical features. Source-aware answer routines cite explicit role labels, linked identity evidence and applicable clauses. An extractive fallback returns relevant source text or abstains. The application has no generative chat model, tool calls from uploaded text, or general world-knowledge lookup. Gemini is disabled by default and can optionally suggest text for selected ink regions. See [LLD](../LLD/README.md).

## Reliability and operations

The prototype uses a short transaction-level advisory lock to coordinate scheduling across workers. It orders eligible firms by least recent claim and allows one active document per firm. Each document has a 90-second lease refreshed on stage changes and during long extraction. Workers fence writes by lease token, reclaim expired leases, and back off transient failures for 2 and 4 seconds. After three attempts a job is Failed. An accountant or administrator can explicitly retry a processing failure. Unreadable originals require a new upload. Extraction runs for at most six minutes and bounds PDF pages, image pixels and raster dimensions. The worker stages, metrics query and queue live in PostgreSQL and survive stateless service restarts.

Monitor `uv run python -m scripts.operational_snapshot` and the worker's structured job logs. Track oldest eligible job age, queued counts by firm, completion duration, lease expiry and failure stage. Prototype alerts can start at >120 seconds oldest ready-to-claim job for five minutes, >5% failed jobs over 15 minutes, or search p95 above 750 ms over five minutes after excluding deployment warmup. In production, aggregate HTTP durations and status at the gateway, separate cache hits and cold queries, and track worker wall time by OCR/native mix. Route OCR timeouts and vendor 429s through bounded retries or review. An external inference circuit breaker and sustained alerting are proposed production services.

## Production capacity assumptions

| Signal | Planning assumption | Derived load |
| --- | --- | --- |
| Active accountants | 4,000 monthly, 1,500 daily, 300 simultaneous in busy windows | 1.5 searches per simultaneous user every 30 seconds yields about 15 queries/s. Configure for 30/s burst. |
| Documents | 3,000/day, 5 pages average, 1.5 MB original average | 15,000 pages/day, 4.5 GB/day originals, approximately 1.64 TB per year before replication. |
| Upload bursts | 20% of daily uploads in 20 minutes | 0.5 docs/s or 2.5 pages/s sustained during that window. Size ingress for short bursts of 5 docs/s. |
| Worker CPU | 45% OCR at assumed 2.5 CPU s/page, 55% native at 0.12 CPU s/page | ~1.19 CPU s/page on average, ~3 CPU cores at sustained peak. At 65% utilization plan at least 5 worker cores, with reserve for hard scans. |
| Search index | 30 chunks/page at 500 bytes per chunk on average before DB/index overhead | ~225 MB/day logical content. Plan ~450 MB/day including indexes/metadata as a starting budget, then measure and add retention/partitioning. |

These are sizing assumptions. Local fixture timings describe this prototype only. API replicas can scale independently from extraction. Move heavy source-preview rendering to a bounded derivative service or object cache. Scale OCR on oldest eligible age and throughput, with per-firm concurrency and page budgets. Replace the global claim lock with fair shard queues or a two-level scheduler once contention is measurable. Keep page work idempotent, retain authoritative publication per document, and enforce OCR/model concurrency separately. Move to a near-region managed Postgres primary with an outbox and deletion lifecycle, a shared candidate cache, tenant-keyed partitions as justified, and backup/restore drills. Use a database role dedicated to the application and add defense-in-depth RLS before onboarding real organizations.

## Cost, privacy and trade-offs

At an illustrative object-storage rate of $0.025 per GB-month, retaining 1.64 TB is roughly $41/month at one year before replica, access, backup, and egress costs. Compute is driven by scan composition rather than document count alone. Use batch usage and measured CPU time for worker budgets. A separate object bucket avoids inflating database backups and leaves the database quota for searchable data. PostgreSQL FTS avoids embedding generation, vector storage and broad transmission of customer text, with weaker coverage for uncommon paraphrases and implied relationships. OCR is English-first. Models may return inaccurate text and can send sensitive image data outside the deployment, so the optional crop path requires deliberate operator configuration and review.

The free tiers are intended for a small synthetic reviewer deployment. Sustained polling consumes Railway credits, Supabase Free can pause after inactivity, and Vercel Hobby is intended for personal, non-commercial projects. See [deployment runbook](../DEPLOYMENT.md) for current limits and the launch verification gates.
