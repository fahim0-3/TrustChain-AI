# Reference Requirements Audit

Reference: [SNH'26 AI track](https://snh.hiringspectov.com/tracks/ai/), especially challenge SNH-AI-05, “TrustChain AI: Self-Auditing AI Decision Engine.”

## Scope

The reference page lists five separate AI challenges. This repository is the TrustChain AI project, so the applicable product target is challenge 05. Challenges 01–04, hackathon registration, and project submission are reference-site content, not workflows for this decision-review application.

“Present” below means the code contains a corresponding implementation. It does not mean the complete runtime path has passed verification. Status changes to “Verified” only after exercising the relevant behavior through the running application or its API/database path.

## Challenge requirements

| Requirement from the reference | Existing implementation | Status |
| --- | --- | --- |
| Identify evidence used by each decision | Proposal/report includes evidence IDs; uploaded invoice was linked to its document, parsed claims, report, and graph | Verified in live browser workflow |
| Track source provenance | Registered issuer, document hash, extraction spans, source relations, and graph projection | Verified in live browser workflow and ledger |
| Detect conflicting evidence | Deterministic contradiction engine and persisted findings | Verified by PostgreSQL lifecycle tests covering conflicting evidence |
| Estimate confidence and uncertainty | Heuristic trust score, score components, audit verdict, missing-evidence findings; UI labels the score as non-probabilistic | Verified in live report and automated workflow tests |
| Identify missing information | Policy checks and report expose missing evidence and fail closed to review | Verified by lifecycle and policy tests |
| Produce a machine-readable trace | Persisted report, JSON export endpoint, workflow stages, ledger events | Verified by authenticated browser download of the JSON report and ledger view |
| Let a reviewer validate extracted claims against their sources | Claim cards show retained source excerpts; authenticated review status and note are written to the ledger; reanalysis saves a new decision snapshot without editing the earlier report | Verified in browser and PostgreSQL lifecycle tests: three source claims reviewed, 83.0 to 98.0 heuristic score, prior snapshot unchanged; rejected required claim forced MANUAL_REVIEW |
| Compare predictions with verified outcomes | Feedback endpoint records reviewer-confirmed decision and match result | Verified live: recorded a REJECT outcome against an APPROVE decision |
| Update confidence for future decisions | Grounded high-confidence attribution updates registered-source reliability used by later scoring | Verified by lifecycle test transferring source reliability across cases; live attribution returned an update confirmation |
| Decision engine | Bounded workflow, deterministic policy and contradiction checks, independent audit, final gate | Verified by live invoice analysis and PostgreSQL lifecycle tests |
| Evidence graph | Case graph endpoint and interactive React Flow explorer | Verified live with evidence, claims, policies, decision, audit, outcome, attribution, and replay relations |
| Audit trail | Timeline plus append-only hash-linked ledger and verification endpoint | Verified live with the fifteen-event chain reported as intact |
| Outcome feedback | Reviewer workflow and persisted feedback API | Verified live; outcome appeared in dashboard, graph, and ledger |
| Error attribution | Evidence-linked attribution; source reliability updates require verified feedback and confidence ≥ 0.8 | Verified live at 85% confidence; attribution appeared in graph and ledger and updated source reliability |

## Cross-cutting project requirements

| Requirement | Finding / action | Status |
| --- | --- | --- |
| Authentication and protected API access | Signed bearer session, public sign-in, protected API routes; production startup rejects placeholder application/database credentials | Verified live sign-in and protected workflow; 401 behavior covered by tests |
| Input validation and upload limits | Pydantic contracts, content signatures, parser limits, and configured MAX_UPLOAD_MB | Verified by 413/415/422 and upload-limit tests; live plain-text, text-PDF, PNG OCR, and image-only PDF OCR uploads succeeded |
| Database persistence and rollback | PostgreSQL/pgvector, migrations, transaction scopes, lifecycle tests | Verified against running PostgreSQL; five lifecycle tests passed; schema is at migration head 0004 |
| Storage readiness and configuration | Health reports the configured backend and checks storage availability | Verified live local-storage upload and readiness; S3-compatible put/get/check passed and the temporary test object was removed; failure path returns 503 in tests |
| Frontend/backend connectivity | Same-origin API and health paths, Vite development proxy, optional VITE_API_BASE_URL | Verified by live browser create, text/PDF/OCR uploads, analysis, feedback, attribution, replay, export, and ledger requests |
| Clear API failures and session expiry | Backend error details are surfaced; a 401 clears the browser session and returns to sign-in | Protected API failure verified in tests; expiry handler implemented but not forced in the browser run |
| Export works for authenticated reviewers | Authenticated JSON download action | Verified live; downloaded the audit report while signed in |
| Responsive layouts and interactive controls | Responsive CSS, decision history, graph, feedback, replay, attribution, and ledger controls | Verified live workflows and no horizontal overflow at 320, 390, 768, and 1440 CSS px |
| Production boundary | One shared workspace password; no user accounts, roles, or per-user case authorization; production secrets and deployment controls are documented | Suitable for a controlled single-operator deployment after deployment configuration; not verified or suitable as a public multi-tenant service |

## Verification log

| Check | Result |
| --- | --- |
| Reference page inspected | Complete |
| Compose configuration parsed | Passed |
| Backend unit tests | Passed: 58 |
| Database lifecycle tests | Passed: 7 against PostgreSQL, including source review, reanalysis, immutable prior report, and rejected-claim gate |
| Frontend TypeScript check | Passed |
| Frontend production build | Passed in Docker using Vite and Nginx; frontend bundle built successfully |
| Running browser workflow | Passed: sample upload, source excerpt review, new 98.0 decision, preserved earlier decision, authenticated export, and ledger integrity; previous text/PDF/OCR, feedback, attribution, and replay workflows remain covered by earlier browser and lifecycle checks |
| Responsive desktop/tablet/mobile review | Passed: 320, 390, 768, and 1440 CSS px; no horizontal overflow. New source-review grid verified at 320 and 390 px |
| Browser console | No errors during the live review flow |
| Authenticated end-to-end smoke path | Passed: 2.2 seconds in one local run including sign-in, upload, analysis, three synthetic claim reviews, reanalysis, graph, timeline, export, and ledger verification; not a performance benchmark |
| S3-compatible storage | Passed: real S3-compatible put/get/readiness check; temporary object removed |
| Runtime and migration | Backend, PostgreSQL, local storage, and MinIO healthy; Alembic at 0004 head; ledger intact at 15 events |
| Diff whitespace check | Passed |

## SNH'26 judging readiness

The official rules weight technical implementation 25%, innovation and originality 20%, problem solving and impact 20%, user experience 15%, scalability and feasibility 10%, and presentation and demonstration 10%. The repository maps evidence to each published criterion in `submission/README.md` and the editable deck follows the official PPT section order.

| Submission requirement | Evidence | Status |
| --- | --- | --- |
| Challenge fit and required AI outputs | Decision engine, evidence graph, confidence mechanism, audit trail, outcome feedback, and error attribution are mapped to live features in this audit | Verified |
| Technical and UX demonstration | Browser workflow and authenticated API path; one-click synthetic fixture uses real upload and analysis endpoints | Verified after build and live smoke run |
| Reproducible technical evidence | Versioned 100-case synthetic evaluator and explicit scope/limitations | Verified: 100/100 expected labels; fixture-only result |
| Presentation and demo | Editable deck and timed walkthrough packaged under `submission/` | Prepared; deck layout and package validation passed |
| Participant identity and official registration fields | Registration ID, project ID, name, and submission links | Must be filled by participant |
| Originality and AI-assistance declaration | Disclosure template records Codex assistance and identifies participant provenance details to complete | Prepared; participant must confirm truthful project history |
| External submission | Presentation/PDF Drive link, public source URL, and demo video under five minutes | Not submitted from this repository |

