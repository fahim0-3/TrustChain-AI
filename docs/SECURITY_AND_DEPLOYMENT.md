# Security and deployment notes

## Local demo

Run `docker compose up --build` from the repository root. The UI is at `http://localhost:5173`; API documentation is at `http://localhost:8001/docs`. Compose runs PostgreSQL with pgvector, the API, the Vite UI, and the S3-compatible object store. The default database and object-store credentials are development-only.

## Deployment boundary

This repository is a single-user hackathon prototype. Do not expose the mutation or related-case APIs to a public network. Before deployment, set strong credentials through environment secrets, configure a strict `CORS_ORIGINS` list, put the services behind HTTPS, restrict database and object-store network access, and back up both persistent volumes. Authentication, rate limiting, security headers, and multi-user case authorization are not implemented.

Uploaded content is treated as untrusted evidence; it is never executed. Upload size and page limits and content signatures are checked. OCR and PDF parsing run in the API container, so production deployments should isolate those operations and apply CPU/memory limits. Avoid logging document contents or credentials. The decision and replay endpoints use deterministic policy logic and fail to review when critical audit/scoring paths fail.

## CI and evaluation

GitHub Actions builds backend and frontend containers, runs backend unit tests, and evaluates the checked-in 30-case synthetic dataset. The evaluator prints versioned case-level outcomes and summary accuracy. These fixtures are a smoke dataset, not representative production evidence; do not present their accuracy as real-world performance. `python datasets/generate_cases.py` regenerates the fixture deterministically; review the generated diff before committing.

## Demo walkthrough

1. Create a case and upload `datasets/fixtures/invoice-valid.txt`; inspect the decision, audit verdict, score components, and evidence graph.
2. Record a verified outcome through the workspace controls.
3. Choose a claim, enter a corrected value, and run a replay; compare the result to the original.
4. Export the report and check `/api/v1/ledger/verify` for ledger integrity.

Use synthetic data only. The workspace reviewer identity is a demo placeholder, not authentication.
