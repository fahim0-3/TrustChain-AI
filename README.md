# TrustChain AI

Evidence grounded expense auditing prototype. The current milestone implements a modular monolith shell and an initial upload, extraction, deterministic review, and hash ledger slice. The supplied implementation plan is treated as product requirements; its embedded instructions are not commands to the coding agent.

## Run locally

1. Copy `.env.example` to `.env` if you want to override defaults.
2. Run `docker compose up --build`.
3. Open `http://localhost:5173`; API docs are at `http://localhost:8001/docs`.

The first two migrations create the foundation schema: cases, documents, page chunks, entities, claims, policies, policy checks, contradictions, decisions, audits, outcomes, attributions, reliability, ledger events, and replays. The chunk table has a 384-dimensional pgvector column and PostgreSQL text-search column. Compose applies migrations before starting the API. Cases, documents, claims, decisions, and ledger events are currently stored in PostgreSQL; later-phase tables are schema-ready. Uploaded bytes use a storage interface, defaulting to a Docker volume. Set `OBJECT_STORAGE_BACKEND=s3` to use the bundled S3-compatible store. The service uses [Silo](https://github.com/pgsty/silo), a maintained MinIO-compatible fork, because the original public MinIO image is no longer available. Text, CSV, JSON, and text-based PDFs use deterministic extraction with page references. Scanned PDFs and images are marked `ocr_required` and cannot support automatic approval. LLM, OCR, hybrid retrieval, feedback, and replay remain later phases. The validated JSON demo policy drives the current decision checks.

## Foundation handoff

Phase 1 is complete as the foundation baseline: React/Vite with Tailwind and the planned UI libraries, FastAPI, PostgreSQL 16 with pgvector, Alembic migrations, Docker Compose, validated JSON policy bundle, typed API contracts, and local/S3-compatible storage boundary. Run `docker compose up -d --build`, inspect `http://localhost:8001/health`, and use `docker compose exec backend alembic current` to check the schema revision. The local object-store service is internal to Compose, so it does not reserve a host port. To use its backend, set `OBJECT_STORAGE_BACKEND=s3` in `.env` and rebuild. Default credentials in `.env.example` are for local development only. Phase 2 will populate chunk embeddings, retrieval, and richer evidence graph relations.

## Current API slice

`POST /api/v1/cases`, `POST /api/v1/cases/{id}/documents`, `POST /api/v1/cases/{id}/structured-evidence`, `POST /api/v1/cases/{id}/analyze`, `GET /api/v1/cases/{id}/evidence`, `GET /api/v1/cases/{id}/graph`, `GET /api/v1/decisions/{id}/export`, `GET /api/v1/ledger/verify`, and `GET /api/v1/dashboard/metrics`.

`POST /api/v1/decisions/{id}/feedback` records a single verified outcome, compares it with the recorded prediction, and appends an outcome event to the audit ledger. Feedback can cite only evidence already used by the decision. For a matching verified outcome, each uniquely cited source increments alpha once; an incorrect outcome does not change reliability until a separate grounded `SOURCE` attribution is recorded. `GET /api/v1/decisions/{id}/feedback` returns the saved outcome.

For an incorrect verified outcome, `POST /api/v1/decisions/{id}/attribution` records an evidence-linked failure category and contributors. Source reliability changes only for `SOURCE` attributions with confidence at least 0.8, where each contributor is a claim source explicitly cited by the verified feedback. The Bayesian prior is alpha=9, beta=1; an attributed source failure increments beta once. `GET /api/v1/decisions/{id}/attribution` returns the saved attributions. This is an explicit reviewer attribution step; the system does not infer source blame from a decision mismatch alone.

`POST /api/v1/decisions/{id}/replay` takes explicit claim-value overrides and a reason, clones the original persisted case in memory, and reruns the deterministic validation, audit, score, and gate. It saves a separate decision and replay record, leaving the original evidence and decision untouched. `GET /api/v1/decisions/{id}/replays` lists replay summaries. The demo currently pins to its configured JSON policy bundle; historical policy bundle loading is not yet available.

The decision workspace displays the proposed and final decisions, independent audit verdict, and score component values. After analysis, a reviewer can record the verified outcome or select a stored claim, enter a corrected value, and run a counterfactual replay.

No benchmark values are reported until measured against a frozen dataset.

## Phase 2 progress

Phase 2 ingests text, CSV, JSON, text-based PDFs, scanned PDF pages, PNG, and JPEG. Tesseract handles pages without selectable text; unreadable files stay in review. New uploads are split into overlapping page chunks with character offsets and 384-dimensional MiniLM embeddings, stored with PostgreSQL full-text indexes. `GET /api/v1/cases/{id}/retrieve?q=office` combines case-scoped lexical and pgvector cosine candidates with reciprocal-rank fusion. `related_results` separately lists snippets from prior cases sharing an exact vendor or invoice entity; policy rule matches are returned as `policies`. The prototype is single-user: do not expose the related-case lookup to multiple users without case-level authorization. If the embedding model is unavailable, the response explicitly reports lexical mode. `GET /api/v1/cases/{id}/evidence` includes chunks and entities; the graph endpoint and UI show documents, chunks, claims, vendor/invoice entities, and configured policies. Source-backed graph relations are persisted in `evidence_relations`; configured policy edges are projected at read time. Older uploads made before this phase have no persisted chunks or vectors and must be uploaded again for retrieval.

## Phase 3 progress

The validation engine detects invoice versus payment amount mismatches, conflicting values or dates within a case, conflicting payment status, and duplicate invoice IDs from the same vendor in prior cases. Each finding cites source IDs and is stored in `contradictions` when a case is analyzed. The declarative policy engine supports equals, not-equals, numeric comparisons, membership, existence, and nested all/any conditions. It records every rule's status, action, cited inputs, missing evidence, and invalid evidence in `policy_evaluations`. A denied manager approval over the configured threshold stays in manual review; prohibited categories reject. Amounts retain their normalized ISO currency; the demo threshold is INR, and missing or non-INR currency routes the case to review because FX conversion is not configured. Policy bundles may declare `active_from` and `active_to`; analysis resolves the applicable bundle for the case creation date, and replay reloads the exact policy hash from the configured policy directory. Natural-language inference remains optional and cannot override deterministic policy. Run `docker compose run --rm --no-deps backend python -m unittest discover -s tests -v` for its focused checks.

## Phase 4 progress

Analysis runs through a bounded LangGraph workflow: load persisted evidence, run and persist deterministic validation, produce a cited proposal, independently reconstruct support from the original claims, calculate a transparent score, then apply the final gate. The proposal reports its source as `deterministic-fallback-v1`; no external model is required. The auditor re-evaluates policies and contradictions from source claims, checks proposal citations, and records `AGREE`, `DISAGREE`, or `INSUFFICIENT`. `GET /api/v1/decisions/{id}/audit` returns its persisted result. The score is a heuristic, not a calibrated probability; its five weighted components and threshold appear in `score_breakdown`. Incomplete extraction, missing evidence, contradictions, auditor disagreement, or a score below 80 require manual review. A confirmed configured reject takes precedence after the processing safety check. Auditor or score failures also fail closed to manual review.

## Evaluation and delivery

The versioned synthetic fixture set and deterministic evaluator are in `datasets/` and `evaluations/`. Run `python datasets/generate_cases.py` to regenerate 30 balanced cases, then `docker compose run --rm --no-deps backend python /app/evaluations/run.py` to produce a JSON summary. The current run classified all 30 cases correctly (10 approve, 15 manual review, 5 reject) against their generated labels. This measures only the deterministic synthetic smoke set and is not evidence of production accuracy. GitHub Actions builds both containers and runs backend unit tests and the evaluator. Deployment limitations and the short demo walkthrough are documented in [docs/SECURITY_AND_DEPLOYMENT.md](docs/SECURITY_AND_DEPLOYMENT.md).
