# Evaluation

Release verification uses a real PostgreSQL database, real PDF rendering and OCR, and a separate live worker for the browser and candidate runs. The recovery test injects one exception into the live PostgreSQL transaction after chunk writes and before commit. It uses a real database and parser, then invokes a new worker to retry. The public suite uses synthetic sources. Candidate inputs, source excerpts, credentials and the detailed candidate run are kept privately.

## Repeatable public checks

With the development setup in the [README](../README.md), run `uv run python -m pytest -q`. Select cases with `-k` using the test's identifying word below. For the browser check, run `npm run test:browser` from `frontend/` while the API and worker are running. Here, **Pass** records a check that was exercised in a local verification run.

| ID | Input and precondition | Reproduction | Expected | Observed evidence | Result |
| --- | --- | --- | --- | --- | --- |
| A01 | New user and synthetic practice | `-k login_logout` | Logout invalidates session, good password signs back in | `200`, `401`, `401`, `200` for logout, identity, bad and good login | Pass |
| A02 | Authenticated owner, unrelated request `Origin` | `-k login_logout` | Cross-origin write denied | `403` | Pass |
| A03 | New user and existing client's URL | `-k practice_and_workspace` | Signup grants no membership | Empty firm list and `404` for direct URL | Pass |
| A04 | Assigned accountant, second same-firm client | `-k practice_and_workspace` | Access only assigned workspace | Assigned `200`, unassigned `404` | Pass |
| A05 | Other-firm actor uses an existing client ID | `-k practice_and_workspace` | Other firm denied | `404` | Pass |
| A06 | Accountant and client contact in same workspace | `-k practice_and_workspace` | Non-admin cannot assign or create clients, client cannot retry | All three disallowed paths returned `403` | Pass |
| A07 | Former member with a current session | `-k practice_and_workspace` | Removal immediately blocks API access | `404` with the existing cookie | Pass |
| U01 | Six concurrent exact-byte uploads | `-k dedup_concurrent` | One stable ID and one insertion | 1 unique ID and 5 duplicates | Pass |
| U02 | Same name with changed bytes and same bytes in second workspace | `-k dedup_concurrent` | Independent documents | Two distinct IDs in source workspace and one independent ID in second | Pass |
| U03 | Invalid signature and oversized PDF | `-k input_signature` | Reject before creating jobs | `415` and `413` | Pass |
| U04 | 50 PDFs already queued | `-k input_signature` | 51st rejected, duplicate still accepted | `409` and duplicate `202` | Pass |
| W01 | Existing index and queued second document | `-k atomic_publish` | Existing search works, queued content absent | Existing cached answer returned, queued content got no-answer | Pass |
| W02 | Abandoned lease and damaged file in another firm | `-k atomic_publish` | Lease reclaimed and corrupt file fails clearly | Attempt 2, Failed at validation | Pass |
| W03 | Inject exception after chunk insert in a real worker | `-k atomic_publish` | No partial chunks, bounded retry publishes once | Zero failed-attempt chunks, next attempt Ready | Pass |
| W04 | Processing fails repeatedly | `-k exhausted_job` | Three attempts, Failed, then authorized manual retry | Exactly three attempts, no partial export, eventual Ready | Pass |
| S01 | Repeat query before and after new index | `-k atomic_publish` | HIT on repeat and MISS after publish, new answer visible | MISS/HIT and a post-publish MISS with new supplier | Pass |
| S02 | Ready wrong-document filter and second workspace | `-k atomic_publish` | No evidence from primary document | Both no-answer results; chat scoped to second workspace | Pass |
| S03 | Open status, original, export and citation in wrong scope | `-k atomic_publish` | Require workspace and document authorization on every endpoint | Four endpoints accessible in scope, all denied for wrong workspace and firm | Pass |
| S04 | Independently generated transport agreement | `-k exact_clause` | Specific rule on page 4 and authorized PNG | 9 calendar days and valid page 4 PNG | Pass |
| S05 | Unrelated question against the agreement | `-k exact_clause` | Abstain without citation | Empty citations | Pass |
| B01 | Chrome, clean session and local live services | `npm run test:browser` | Upload to Ready, duplicate reuse, inspect source, repeat chat, switch context, validate access | One real-browser scenario passed, including 390px layout and no page errors | Pass |

Extraction-specific pytest tests exercise exact row and field evidence, mixed native/image pages and conservative OCR review. Retrieval-specific pytest tests cover specific deadlines, named registrants, misleading compound words, absent evidence, identifiers and credit-note references.

## Private candidate run summary

The local HTTP, PostgreSQL and worker run processed all 15 supplied files. Fourteen reached Ready and the intentionally damaged PDF failed at validation. **24/24 checks passed.** Row review matched 173/173 register rows and 2,076/2,076 cells against an independent reference extraction. Both visually verified scanned identifiers matched. The timber totals reconciled to a documented discrepancy of 75.00. A legible handwritten note was anchored and transcribed on the scan. More ambiguous timber PDF margin and receiving-log ink retained review status. Multi-document queries returned the expected entity roles and separate registration evidence. The long-document query included the operative clause on page 13, the standard deadline on page 1, and the separate service notice. Twelve unauthorized reads across cross-firm and same-firm unassigned cases were denied.

Upload acknowledgement measured 5.1–43.4 ms on the native run. Observed Ready time ranged from 4.59–27.37 s, including time in the queue and poll granularity. One repeated scoped question measured 31 ms on the first retrieval and less than 1 ms on a cache hit. A clean Linux Docker run repeated all 24 candidate checks successfully after repairing a scan-table header recovery case. With the API and worker constrained to 512 MiB and 1 CPU each, the measured cold search took 103.98 ms and its repeat took 0.01 ms. Chrome passed the production container workflow, including an independently timed chat draft regression. The replacement image was built with the audited dependency lock. All 19 Python tests passed against the running local PostgreSQL database. The cloud Storage contract test uses a mock transport and does not test a live bucket.

These are local observations from small runs. The measured review case to improve next is reliable transcription of handwriting in compressed, multi-page document images.
