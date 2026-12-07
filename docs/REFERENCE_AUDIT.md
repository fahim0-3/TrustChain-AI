# Reference Requirements Audit

Reference: [SNH'26 AI track](https://snh.hiringspectov.com/tracks/ai/), especially challenge SNH-AI-05, “TrustChain AI: Self-Auditing AI Decision Engine.”

## Scope and scoring

The reference page lists five separate AI challenges. This repository targets challenge 05; challenges 01–04 and hackathon registration/submission are not product workflows. The official rules weight technical implementation 25%, innovation 20%, problem impact 20%, user experience 15%, scalability 10%, and presentation/demo 10%.

“Verified” below means a relevant browser/API/database path or focused automated test passed. It does not mean independently validated production quality. Synthetic test results do not establish real-world model or extraction performance.

## Challenge and product requirements

| Requirement | Implementation and evidence | Status |
| --- | --- | --- |
| Identify evidence used by each decision | Reports retain evidence IDs; uploaded documents, extracted claims, policy checks, audits, and decisions are linked in the evidence graph. | Verified in live browser workflow and PostgreSQL lifecycle tests |
| Track source provenance | Issuer registration, document hash, extraction spans, source relations, and ledger events retain provenance. | Verified in live browser workflow |
| Detect conflicting evidence | Deterministic contradiction checks persist findings and gate unsafe approvals. | Verified by PostgreSQL lifecycle tests |
| Estimate confidence and uncertainty | Transparent heuristic score, score components, missing-evidence findings, audit verdict, and non-probabilistic UI label. | Verified in live report and automated workflows; calibration remains unmeasured |
| Identify missing information | Policy checks expose missing evidence and fail closed to review. | Verified by lifecycle and policy tests |
| Produce a machine-readable trace | Persisted report, JSON export, workflow stages, and append-only hash-linked ledger. | Verified in authenticated browser workflow and API tests |
| Discover and browse decisions | A public API catalog lists workspace endpoints; authenticated case and decision lists support pagination and decision/case filters, with organization and submitter ownership scope. | Verified in PostgreSQL integration tests |
| Validate claims against their sources | Reviewers confirm or flag source excerpts; notes enter the ledger; reanalysis creates a new decision snapshot and preserves the prior report. | Verified in browser and PostgreSQL lifecycle tests |
| Compare predictions with verified outcomes | Reviewer feedback is persisted and linked to the decision. | Verified in browser workflow and database tests |
| Update future source reliability | High-confidence evidence-linked source attribution adjusts registered-source reliability for later decisions. | Verified in lifecycle tests and prior live demo |
| Decision engine | Bounded workflow, policy and contradiction checks, independent audit, and deterministic final decision gate; optional hosted proposal provider is selected automatically when configured. | Verified in live and automated workflows; live provider call not verified |
| Evidence graph | Case graph endpoint and interactive React Flow explorer. | Verified in browser workflow |
| Audit trail | Timeline and per-organization hash-linked ledger with verification endpoint. Tenant chains prevent one organization's activity from affecting another's visible count or integrity check. | Verified in new PostgreSQL integration tests |
| Error attribution and replay | Evidence-linked attribution, reliability update, and replay from an immutable decision snapshot. | Verified in browser and lifecycle workflows |

## Cross-cutting checklist

| Requirement | Current finding | Status |
| --- | --- | --- |
| Authentication and protected API access | Signed bearer sessions; configured submitter/reviewer/admin roles; organization and submitter ownership checks; startup rejects placeholder production credentials. | Covered by unit, integration, and prior live browser checks |
| Input validation and upload limits | Pydantic validation, content-signature checks, parser limits, and configured upload limits. | Covered by tests for invalid payloads, content types, and upload limits |
| Database persistence and migration parity | PostgreSQL/pgvector; Alembic chain through 0009; model metadata and migrations agree, including lexical GIN index, evidence-relation uniqueness, and organization-scoped issuer references. | PostgreSQL migration and `alembic check` passed |
| Tenant isolation | Cases, review queues, dashboard metrics, sources, and ledger reads are scoped by organization; tenant ledger sequence/hash are independent. | New PostgreSQL integration tests passed |
| Tenant source identity | Issuer references are unique inside each organization, allowing different organizations to register the same external supplier reference. | PostgreSQL migration and integration test passed |
| Shared production request limits | Production requests use atomic PostgreSQL per-client/minute buckets; local development retains an in-memory limiter. Database errors fail closed with 503. | PostgreSQL integration tests passed for shared counters, minute rollover, and database failure behavior |
| Forwarded client IP trust | Uvicorn trusts forwarded addresses only from the frontend's fixed address on a dedicated Compose subnet; Nginx overwrites the forwarding header. | Compose configuration parsed; container runtime unavailable for live network validation |
| Storage and configuration | Local storage supports development; S3-compatible integration and readiness are available. Required production secrets are validated. | Prior live storage checks and automated failure tests passed; deployment-specific credentials remain unverified |
| Frontend/backend connectivity | Same-origin API and health paths, Vite development proxy, and optional API base URL. | Prior end-to-end browser/API workflow passed |
| Error and loading behavior | API details are surfaced, session expiry clears browser auth, and UI exposes loading/empty/error/success states. | Covered by UI implementation and prior browser workflow; forced session-expiry browser test remains outstanding |
| Responsive UX | Responsive workspace, graph, dialogs, forms, review controls, and ledger. | Previously checked at 320, 390, 768, and 1440 CSS px; current build typecheck/build pass |
| Production boundary | User/role/organization configuration is deployment-managed; no account administration screen and no tenant-specific policy editor. | Disclosed limitation; configuration and policy administration need deployment/operator setup |

## Verification record

| Check | Result |
| --- | --- |
| Reference requirements inspected | Complete for applicable SNH-AI-05 product scope |
| Backend unit tests | 120 passed, including synthetic provider preflight, default Groq routing, timeout fallback, and no-network fixture failure |
| PostgreSQL lifecycle/integration tests | 21 passed, including current/legacy issuer history and crediting only newly rewarded sources, including tenant ledger isolation, decision-list ownership, tenant-scoped issuer references, shared rate-limit rollover, and fail-closed behavior when limiter storage is unavailable |
| Alembic migrations | Upgraded through 0009; `alembic check` reported no new operations |
| Frontend pure behavior tests, TypeScript check and production build | 6 behavior tests passed; typecheck/build passed |
| Deterministic evaluator | 100/100 expected labels on the generated synthetic fixture set; this is not independent accuracy evidence |
| Compose configuration | `docker compose config --quiet` passed with the dedicated network and exact proxy IP |
| Docker runtime | Not run: Docker daemon/socket unavailable in this environment |
| Live provider | Not verified: no hosted provider key configured; deterministic fallback remains available |
| Latest browser run | Passed: admin sign-in, real UI intake, three source confirmations, new APPROVE at 98/100 with earlier MANUAL_REVIEW at 77/100 preserved; issuer attribution history visible and all 51 tenant events VERIFIED at that observation; no console errors |
| Real invoice, retrieval, grounding, and calibration metrics | Not established; independently labeled evidence is required |
| Participant registration, public demo video, and presentation link | Participant-supplied submission fields remain outstanding |

## Remaining score deductions that require external evidence

The code and reproducibility issues identified in the prior audit have been addressed: production provider auto-routing is enabled when a key exists, per-organization ledger reads no longer expose a global count, migration drift is fixed, and production rate limiting is shared across workers through PostgreSQL. These changes improve the repository evidence; they do not justify claiming a guaranteed judge score.

The remaining items cannot be truthfully filled with generated claims:

1. **Impact and model-quality evidence:** the existing 73-file OCR evaluation reported 0.1371 micro F1 and 0/73 exact invoices; that is a real gap for scanned-document use. Rework and re-evaluate OCR against a fresh, human-labeled set that can be lawfully used. Also measure false approvals, retrieval, answer grounding, confidence calibration, and hosted-provider behavior separately. Existing perfect decision scores come from generated synthetic fixtures and are not real-world evidence.
2. **Presentation evidence:** record the actual demo, verify the link is accessible, and add participant-provided registration/project details and presentation link. The source repository can be linked, but private/user-specific fields must come from the participant.
3. **Deployment validation:** run the Docker stack and live provider configuration in the target deployment environment; the local environment used for this audit has no Docker daemon or live provider secret.

The [submission pack](../submission/README.md) records the evidence, runbook, and fields still needed. The official event rules should be checked for any post-deadline update notice before relying on submission changes.

## Focused hackathon sprint checklist

| Priority | Implemented | Tested and verified |
| --- | --- | --- |
| Repair issuer learning history | Versioned ledger payload decoding, normalized source key matching, legacy compatibility, and precise newly credited sources | PostgreSQL tests cover decrease, increase, mixed old/new credits, and legacy payloads; browser shows the actual attribution |
| Demonstrate cross-case learning | `submission/demo_smoke.py --learning` creates distinct invoices, an attributed synthetic source error, an unrelated control, replay, and immutable snapshot checks | Live HTTP + PostgreSQL + local object storage run passed: 98 → 96.36 for the affected issuer; control 98 → 98; original reports unchanged; replay REJECT; ledger valid. [Recorded output](../submission/learning-demo-result.json) |
| Repair provider demonstration | Synthetic claims explicitly verified, deterministic preflight before network, auto/default Groq routing, actual usage/fallback metadata | Four focused tests passed with simulated provider transport. No-key CLI correctly returns configuration_required after successful preflight. Live provider remains unverified because no API key is available |
| Clarify confidence | Scores and thresholds use /100 across overview, queue, recent decisions, graph, timeline, and passport; Bayesian issuer estimates and recorded-outcome diagnostics explicitly labeled | Frontend typecheck/build and browser review passed; graph/dashboard tests passed. Twenty outcomes are a display threshold, not calibration evidence |
| Repair judge walkthrough | Admin role, English-only scenario, cross-case learning and control, honest provider fallback and synthetic-outcome descriptions | Browser source-review/approval/history/ledger path and full synthetic API smoke passed. Five-minute runbook prepared; final participant video is not recorded |
| Improve OCR on independent English documents | Deferred as planned; existing evaluation tooling retained | Not completed; historical weak OCR result still disclosed |
| Establish reviewer benefit | Deferred as planned | No permissioned user pilot or measured time saving; no impact metrics invented |

The recorded learning run uses the native FastAPI/Vite development servers, PostgreSQL 16, local object storage, embeddings disabled (lexical retrieval), and the deterministic provider. It is one synthetic host observation and does not validate Docker networking, hosted inference, OCR quality, or production latency. No database migration or new API endpoint was needed. The event payload adds `reliability_sources` for newly credited evidence; legacy events still use their original evidence list.

## Four local review features

| Feature | Implementation | Verification |
| --- | --- | --- |
| Actionable review checklist | Shows simultaneous blockers and opens claim, missing-field, policy/audit, attachment, or reanalysis actions. Reflects current claim reviews while marking saved findings stale until analysis | Pure tests cover simultaneous blockers, rejected optional claims, and reanalysis; browser followed checklist → source verification → new approval |
| Saved-decision comparison | Reads two saved same-case reports, including claim values/statuses and document/policy/score differences; missing legacy snapshots are explicitly disclosed; older decisions can be loaded | Pure tests cover changed inputs, legacy reports, cross-case rejection, and unchanged originals; browser showed 77/100 → 98/100 alongside saved claim review changes |
| Local evidence search | Existing retrieval route accepts `mode=lexical`; UI displays real matching chunks and opens original text/images or rendered PDF pages | PostgreSQL test asserts no embedding calls, real chunk/page IDs, empty results, invalid inputs and tenant isolation; browser searched and opened original text plus a rendered second PDF page |
| Exact duplicate intake warning | Hash preflight, accessible-case navigation, required reason to re-upload; server-side hash/recheck and transaction lock; reason and actor recorded in ledger | PostgreSQL tests cover submitter/tenant privacy, deliberate continuation, a concurrent-upload recheck, validation, and cleanup; browser exercised existing-case navigation, confirmation and new-case intake |

The browser run also confirmed that a newly attached document marks the old report stale. Mobile/tablet verification at 320, 390, and 768 CSS pixels found no page overflow; a 520-pixel comparison table stayed inside a 328-pixel scrolling panel. An identical file can be selected again after attachment. Vite root cleanup avoids duplicate React roots during development updates; a fresh browser run had no console errors. Switching from admin to submitter cleared prior review state. In-flight responses from an older session are discarded. Production Docker execution remains unverified without a running Docker daemon.

## Application usability overhaul — 7 December 2026

The previous overview combined intake, reports, source verification, analytics, outcomes, and technical details into one long screen. Navigation relied on a sidebar, advanced controls dominated the normal review flow, and overlapping styles made layout changes inconsistent. The redesign keeps the existing React/FastAPI/PostgreSQL architecture and workflows, uses one white design system, and organizes tools around the user's current task.

| Requirement | Implemented | Tested and verified |
| --- | --- | --- |
| Replace the sidebar | Rounded horizontal links, Workspace and account menus, separate New case action | Desktop/mobile navigation, outside-click and Escape dismissal; submitter hides reviewer/admin entries |
| Focus every workspace screen | Separate overview, cases, review queue, intake, issuers, insights, and ledger | Each screen opened in the running application using real local data |
| Organize the case workspace | Summary, source review, evidence, decision history, outcomes/replay, audit/graph | Checklist → source confirmation → new analysis; MANUAL_REVIEW 77 → APPROVE 98; earlier saved inputs preserved and compared |
| Make cases findable | Server-side case-name search, status filtering, bounded pagination; paged/searchable review queue | PostgreSQL tests cover combined filters, case-insensitivity, literal wildcard characters, pagination, tenant and submitter scope; browser filtered a saved RESOLVED case |
| Make forms practical | Native form validation, bounded title, positive payment amount, disabled empty intake, busy protection, optional sections | Browser rejected a negative payment amount; empty intake disabled; sample intake created actual persisted cases; duplicate issuer errors retained entered fields and appeared as alerts |
| Reduce repetitive controls | Optional notes/corrections, issuer histories, ledger hashes and provider details expand on demand; one Export menu and stale banner | Browser expanded correction controls, issuer history, ledger event details; JSON trace and HTML passport downloaded successfully |
| Keep evidence accessible | Side-by-side source review on desktop; original appears before claims on mobile; search opens exact source pages | Real TXT preview and second-page PDF rendering; attachment detected an exact duplicate, required a reason, then preserved the earlier decision and marked it stale |
| Repair evidence search | Literal fragment matching supplements PostgreSQL full-text retrieval | Browser search for `1250` found `1250.00`; PostgreSQL test checks amount fragments, real document/page IDs, empty results, invalid input and access scope without model calls |
| Preserve review/outcome operations | Queue assignment/status and resolution notes; outcome recording, replay and attribution retained | Browser saved and reloaded a resolved review; recorded a synthetic outcome and ran replay without changing the live report. Existing database lifecycle tests cover attribution, learning, replay isolation and rollback |
| Restore navigation state | Validated query links, case sections, document title, back/forward and reload | Browser reloaded a saved decision's history section, then used back/forward; invalid query/UUID tests pass; submitter's direct admin-ledger link returned to overview |
| Use responsive layouts throughout | Labeled case cards on phones, responsive forms/grids, bounded comparison/graph surfaces, correctly anchored menus | Screens checked at 320/390/768/1440 CSS px; fixed a clipped mobile menu and case-table overflow. Evidence, outcomes, graph, ledger, issuers, queue and intake stayed within narrow page bounds |
| Provide reliable loading/error states | Explicit loading, empty, retry and error states; atomic report/evidence loading; valid HTML entry document | Ledger paged from 50 to 100 actual events; duplicate registration produced a dismissible error alert; fresh browser console had no errors; former Vite initialization failure no longer occurs |

Validation: 120 backend unit tests, 22 PostgreSQL integration tests, and 8 frontend behavior tests passed. Frontend TypeScript checking, the Vite production build, and `git diff --check` passed. Browser acceptance used the running FastAPI/Vite services, PostgreSQL and actual local object storage with synthetic fixtures. No new dependency or database migration was introduced. This pass verifies local application usability and these workflows; deployment, hosted inference, independent OCR quality, and permissioned user-impact validation retain the limits documented above.
