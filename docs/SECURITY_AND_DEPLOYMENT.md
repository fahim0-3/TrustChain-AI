# Security and deployment notes

## Local demo

Run `docker compose up --build` from the repository root. The UI is at `http://localhost:5173`; API documentation is at `http://localhost:8001/docs`. Compose runs PostgreSQL with pgvector, the API, a static Vite build served by Nginx, and the S3-compatible object store. The default database and object-store credentials are development-only.

## Deployment boundary

For production Compose use, set APP_ENV=production, replace the demo password and signing secret, configure APP_USERS_JSON with individually named users and strong passwords, set a non-default PostgreSQL password in both POSTGRES_PASSWORD and DATABASE_URL, use HTTPS-only CORS_ORIGINS, and replace the default S3-compatible credentials when S3 storage is enabled. The API refuses to start with placeholder application or database credentials. Compose serves a static Vite build through Nginx and binds its host port to loopback; terminate TLS at the deployment ingress and keep database/object-store ports private.

The frontend container reverse-proxies same-origin API and health requests to the backend. Configure VITE_API_BASE_URL only when the API is hosted separately; allow that exact HTTPS origin in CORS_ORIGINS. Vite's development server keeps a localhost proxy for local source editing.

The application issues eight-hour signed bearer sessions for accounts configured in `APP_USERS_JSON`. Each account has a username, password, role (`submitter`, `reviewer`, or `admin`), and `organization_id`. The API enforces role checks and scopes cases, decisions, sources, review queues, dashboard metrics, and ledger events to the account's organization. Submitters can access only cases they created; reviewers and admins can review all cases in their organization. The local demo accounts in `.env.example` are for development only. Account creation and role changes are deployment configuration tasks; there is no account-management screen. The policy bundle is currently shared by the application, so tenant-specific policy administration is not provided. `/health` and sign-in remain public. The in-memory rate limit defaults to 120 API requests per minute per client address. Each response includes an `X-Correlation-ID`; structured JSON logs record request status, duration, and decision-workflow stage timings without logging request bodies, credentials, or document text. Set `LOG_LEVEL` to control the TrustChain logger. Sessions and request limits are process-local.

Uploaded content is treated as untrusted evidence; it is never executed. Upload size and page limits and content signatures are checked. The prompt-injection fixture demonstrates that instruction-like text is stored as document evidence, not application instructions. OCR and PDF parsing run in the API container, so production deployments should isolate those operations and apply CPU/memory limits. Avoid logging document contents or credentials. The decision and replay endpoints use deterministic policy logic and fail to review when critical audit/scoring paths fail.

## CI and evaluation

GitHub Actions builds backend and frontend containers, runs backend unit tests and PostgreSQL lifecycle tests, builds the frontend, and evaluates the checked-in 100-case synthetic dataset. The evaluator prints versioned case-level outcomes and summary accuracy. These fixtures are a smoke dataset, not representative production evidence; do not present their accuracy as real-world performance. `python datasets/generate_cases.py` regenerates the fixture deterministically; review the generated diff before committing.

## Demo walkthrough

1. In **Guided scenario lab**, choose **Clean approval**, **Payment conflict**, **Missing evidence**, or **Prompt injection**, then click **Create case & analyze**. Each fixture runs through the real upload API; inspect the decision, audit verdict, score components, and evidence graph.
2. Record a verified outcome through the workspace controls.
3. Choose a claim, enter a corrected value, and run a replay; compare the result to the original.
4. Export the report and check `/api/v1/ledger/verify` for ledger integrity.

Use synthetic data only. Sign in as a submitter to create and analyze your own cases, as a reviewer to work the review queue and record outcomes, or as an admin to register sources and inspect the organization ledger. The demo account roles all use the `demo` organization; configure distinct organization IDs in `APP_USERS_JSON` to exercise tenant isolation.

For a headless end-to-end API check, run `python submission/demo_smoke.py` after starting the Compose stack. It creates a persisted synthetic case and reports local workflow timing; it does not use canned API responses.

## Live provider verification

For hosted inference without a paid API key, create a free Groq key at https://console.groq.com/keys, then set `LLM_PRIMARY_PROVIDER=groq`, `GROQ_API_KEY=<your key>`, and `LLM_MODEL=openai/gpt-oss-20b` in the ignored `.env` file. Set `EMBEDDINGS_ENABLED=false` to avoid the local MiniLM embedding model; retrieval then uses lexical search. Document OCR still uses bundled Tesseract. Groq requests always use its official endpoint; `LLM_API_BASE_URL` applies only to OpenAI. Run `docker compose up -d --build backend`, then `docker compose run --rm --no-deps backend python /app/evaluations/provider_smoke.py`. This explicitly calls the configured model with synthetic claims and checks its citations, independent audit, and final gate without changing the database. It exits 2 when configuration is absent, 1 on fallback or failed checks, and 0 on success. It never prints API keys. Groq's free tier has account-specific rate limits; keep the key out of commits and use synthetic demo data. A successful deterministic fallback is not counted as a successful live provider check. The existing OpenAI option is still available with `LLM_PRIMARY_PROVIDER=openai`, `OPENAI_API_KEY`, and `LLM_MODEL` and may incur charges.

Provider routing skips external requests when a configured reject is confirmed, extraction is incomplete, required evidence is missing, contradictions remain, a policy requires manual review, or no claims exist. These paths record a `routed_*` reason in the saved proposal. For complete approval candidates, a failed or invalid provider response falls back to the deterministic proposal; the independent audit and decision gate still run. The live smoke check uses a complete synthetic case so it exercises the hosted path.

## Learning demonstration

Register a verified issuer, select it for an invoice upload, and analyze a complete INR invoice. Record an incorrect verified outcome and a high-confidence source attribution tied to that invoice. Upload a different invoice with a new invoice ID under the same registered issuer, then compare the source-reliability score component. An unrelated registered issuer retains its separate history. This demonstrates transfer across cases; it does not establish calibrated confidence or real-world accuracy.

New replay reports use their original immutable inputs. Older decisions lack that snapshot and must be analyzed again before replay. The database lifecycle suite rolls its sample records back and verifies both learning transfer and rollback when a ledger write fails. It substitutes embeddings and object storage, so a separate real-document acceptance run is still needed to assess OCR and storage behavior in the deployment environment.

Policy bundles are hash pinned in decision snapshots. The previous `demo-expense-v1.json` is retained byte for byte for older replays; new analyses use version 2 of `demo-expense.json`. Keep historical policy files when changing a rule. The root policy copy is identical to the active backend policy for local evaluation.
