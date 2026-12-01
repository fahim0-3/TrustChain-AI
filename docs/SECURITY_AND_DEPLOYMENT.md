# Security and deployment notes

## Local demo

Run `docker compose up --build` from the repository root. The UI is at `http://localhost:5173`; API documentation is at `http://localhost:8001/docs`. Compose runs PostgreSQL with pgvector, the API, the Vite UI, and the S3-compatible object store. The default database and object-store credentials are development-only.

## Deployment boundary

This repository is a single-user hackathon prototype. The workspace requires a demo password for API routes and issues an eight-hour signed bearer session; `/health` and the sign-in endpoint remain public. The in-memory rate limit defaults to 120 API requests per minute per client address. Each response includes an `X-Correlation-ID`; structured JSON logs record request status, duration, and decision-workflow stage timings without logging request bodies, credentials, or document text. Set `LOG_LEVEL` to control the TrustChain logger. These controls are suitable for the local demonstration only: do not expose the APIs publicly. Before deployment, set strong `APP_DEMO_PASSWORD` and `APP_SECRET` values through environment secrets, configure a strict `CORS_ORIGINS` list, put the services behind HTTPS, restrict database and object-store network access, and back up both persistent volumes. Sessions and request limits are process-local, and multi-user case authorization is not implemented.

Uploaded content is treated as untrusted evidence; it is never executed. Upload size and page limits and content signatures are checked. The prompt-injection fixture demonstrates that instruction-like text is stored as document evidence, not application instructions. OCR and PDF parsing run in the API container, so production deployments should isolate those operations and apply CPU/memory limits. Avoid logging document contents or credentials. The decision and replay endpoints use deterministic policy logic and fail to review when critical audit/scoring paths fail.

## CI and evaluation

GitHub Actions builds backend and frontend containers, runs backend unit tests and PostgreSQL lifecycle tests, builds the frontend, and evaluates the checked-in 100-case synthetic dataset. The evaluator prints versioned case-level outcomes and summary accuracy. These fixtures are a smoke dataset, not representative production evidence; do not present their accuracy as real-world performance. `python datasets/generate_cases.py` regenerates the fixture deterministically; review the generated diff before committing.

## Demo walkthrough

1. Create a case and upload `datasets/fixtures/invoice-valid.txt`; inspect the decision, audit verdict, score components, and evidence graph.
2. Record a verified outcome through the workspace controls.
3. Choose a claim, enter a corrected value, and run a replay; compare the result to the original.
4. Export the report and check `/api/v1/ledger/verify` for ledger integrity.

Use synthetic data only. The workspace reviewer identity is a demo placeholder, not authentication.

## Live provider verification

Set `LLM_PRIMARY_PROVIDER=openai`, `OPENAI_API_KEY`, and `LLM_MODEL` in your local environment configuration, then run `docker compose run --rm --no-deps backend python /app/evaluations/provider_smoke.py`. This explicitly calls the configured model with synthetic claims and checks its citations, independent audit, and final gate without changing the database. It exits 2 when configuration is absent, 1 on fallback or failed checks, and 0 on success. It never prints API keys. A configured model call may incur provider charges. A successful deterministic fallback is not counted as a successful live provider check.

## Learning demonstration

Register a verified issuer, select it for an invoice upload, and analyze a complete INR invoice. Record an incorrect verified outcome and a high-confidence source attribution tied to that invoice. Upload a different invoice with a new invoice ID under the same registered issuer, then compare the source-reliability score component. An unrelated registered issuer retains its separate history. This demonstrates transfer across cases; it does not establish calibrated confidence or real-world accuracy.

New replay reports use their original immutable inputs. Older decisions lack that snapshot and must be analyzed again before replay. The database lifecycle suite rolls its sample records back and verifies both learning transfer and rollback when a ledger write fails. It substitutes embeddings and object storage, so a separate real-document acceptance run is still needed to assess OCR and storage behavior in the deployment environment.
