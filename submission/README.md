# SNH'26 AI Track submission pack

**Project:** TrustChain AI: Self-Auditing Expense Decision Engine  
**Track:** Artificial Intelligence  
**Challenge:** SNH-AI-05, TrustChain AI: Self-Auditing AI Decision Engine

This folder packages the working application for review. It maps the published challenge and judging criteria to visible product behavior, source code, and reproducible checks. It does not promise a particular judge score.

## Submission form copy

**Problem statement**  
Expense reviewers combine invoices, payment records, vendor history, and policy rules, but a final decision often does not make its evidence, uncertainty, conflicts, or later outcome easy to inspect. This makes approvals harder to review, reproduce, and learn from.

**Proposed solution**  
TrustChain AI extracts source-linked facts from expense documents, compares them with structured payment evidence and configured policy, detects conflicts and missing information, and produces an independently audited decision with a transparent heuristic score. Reviewers can compare extracted claims with source excerpts, record each verification action in the ledger, and create a new decision from reviewed evidence while preserving earlier snapshots. The application stores a machine-readable trace and evidence graph. Reviewers can also record a verified outcome, attribute an error to cited evidence, and replay the original decision against a corrected claim without changing the original record.

**Target users**  
Accounts-payable reviewers, finance operations, expense administrators, and internal auditors who need to explain and reproduce a reimbursement decision.

**Technologies used**  
React, TypeScript, Vite, FastAPI, Python, LangGraph, PostgreSQL, pgvector, SQLAlchemy, Alembic, FastEmbed (`sentence-transformers/all-MiniLM-L6-v2`), PyMuPDF, Tesseract OCR, React Flow, Docker Compose, and Nginx. Groq Chat Completions and OpenAI Responses API are optional proposal providers; provider routing automatically uses Groq or OpenAI when its key is configured, and retains the deterministic proposal path when no key is configured. The deterministic audit and final decision gate remain authoritative.

**Project ID, registration ID, participant name, and submission links**  
Participant: Fahim Saiyad. Registration ID: `SNH-MPUHGJ7C`. Challenge: `SNH-AI-05`. The assigned Project ID has not been located; the organiser's email permits the registered email, `saiyadfahim43@gmail.com`, in its place. Source repository: [fahim0-3/TrustChain-AI](https://github.com/fahim0-3/TrustChain-AI). Presentation: [seven-slide PowerPoint](https://drive.google.com/file/d/1832YMBJe4Nl9pihNyp_Lc17U3vTrHZ7X/view) (anyone with the link can view); [repository copy](TrustChainAI-SNH26-Deck.pptx). Demo video: [TrustChain AI walkthrough](https://youtu.be/jY3mYtuTDac). Do not publish a private demo password, API key, or other secret in the submission form.

## Published judging criteria

| Criterion | Weight | Evidence reviewers can inspect |
| --- | ---: | --- |
| Technical implementation | 25% | Run the Docker Compose stack, upload a document, inspect the persisted report, graph, outcome, replay, decision passport, and hash-checked ledger. See the [demo runbook](DEMO_RUNBOOK.md) and [architecture](ARCHITECTURE.md). |
| Innovation and originality | 20% | The proposal is independently audited against source claims; the final gate remains deterministic; verified feedback and evidence-linked attribution affect future issuer reliability; replay uses an immutable input snapshot; adversarial cases show prompt-injection resistance. |
| Problem solving and impact | 20% | The workflow addresses explainability and reviewability for expense approvals. Impact claims are framed as intended value; no time-saved or real-world accuracy claim is made without field evidence. |
| User experience | 15% | The responsive browser workspace supports guided synthetic scenarios, document intake, prioritized review actions, decision explanation, graph inspection, feedback, replay, and audit history. |
| Scalability and feasibility | 10% | FastAPI, PostgreSQL/pgvector, migration parity, S3-compatible storage, readiness checks, bounded extraction, organization-scoped access, tenant-specific audit chains, and shared PostgreSQL production rate limits are implemented. Account and policy administration remain deployment-managed. |
| Presentation and demonstration | 10% | The editable deck follows the official slide order. The timed walkthrough stays within the submission form's five-minute video limit. |

The percentages above come from the [official rules](https://snh.hiringspectov.com/rules/). The deck order and AI checklist follow the [official PPT format](https://snh.hiringspectov.com/submission/format/).

## Reproduce the application demo

1. Copy `.env.example` to `.env` if the local defaults are not already configured.
2. Run `docker compose up --build` from the repository root and open `http://localhost:5173`.
3. Sign in with a local role account from `.env.example`: `demo-submitter` / `demo-submit-change-me`, `demo-reviewer` / `demo-review-change-me`, or `demo-admin` / `demo-admin-change-me`. The headless smoke script and complete judge walkthrough use `demo-admin`, because issuer registration and ledger inspection require admin permissions. These sample credentials are development-only and must never be used for production.
4. Open **New case → Try a sample case**, choose **Clean approval**, **Payment conflict**, **Missing evidence**, or **Prompt injection**, then click **Create case & analyze**. Each case runs through the normal upload and analysis flow; the clean invoice receives a unique ID to avoid duplicate warnings from earlier demo runs.
5. Compare extracted claims with the displayed source excerpts. Confirm or flag them, then create a new decision to apply the review; the earlier snapshot stays preserved.
6. Follow the [demo runbook](DEMO_RUNBOOK.md) to inspect the graph, trace, feedback, replay, and ledger.

To exercise the same upload, analysis, source review, and reanalysis path without the browser, run `python submission/demo_smoke.py`. It signs in as `demo-admin` using `APP_ADMIN_PASSWORD` or the development-only sample password, never prints it, creates a persisted demo case, checks expected synthetic fields against the fixture, and prints measured runtime details. It needs the Compose application running. The generated case and ledger entries remain in the development database. Add `--learning` to also exercise issuer attribution, a later invoice, an unrelated control, immutable snapshots, and a prohibited-category replay. See [the recorded local result](learning-demo-result.json); rerun the script to obtain current IDs on your database.

## Reproducible evaluation

Run `docker compose run --rm --no-deps backend python /app/evaluations/run.py`. On the checked-in `synthetic_v2.jsonl` set, the full deterministic gate matched all 100 expected labels: 26 APPROVE, 59 MANUAL_REVIEW, and 15 REJECT. Contradiction precision, recall, and F1 were each 1.00; policy-only accuracy was 0.73 and policy plus contradictions was 1.00. The measured citation-ID validity was 1.00 for the full deterministic configuration. Human-labeled retrieval and answer-grounding metrics, hosted-provider latency/cost/tokens, and confidence calibration remain unmeasured until their labeled or captured records are supplied; see [`docs/EVALUATION.md`](../docs/EVALUATION.md).

These are results on a generated, rule-aligned synthetic fixture set. They do not measure real claim distributions, extraction quality, hosted-model quality, calibrated probabilities, or production accuracy. The full gate also scored 1.00 on this same set, so the audit and confidence layers add traceability and fail-closed controls rather than a measured accuracy increase here. The evaluator's 0.04 ms median is the deterministic in-process fixture path only, not end-to-end request latency.

The separate local PDF format check used a text PDF and scanned copy of the same fictional invoice. Human-checked extraction labels gave 7/8 field matches (micro F1 0.9333); the scanned copy missed the total. This checks two file formats of one synthetic invoice and does not establish accuracy on independent real invoices. The reusable scorer and labeling format are in [`docs/EVALUATION.md`](../docs/EVALUATION.md).

One local authenticated smoke run on 6 December 2026 completed in 30.9 seconds. It included sign-in, case creation, upload and extraction, initial analysis, review of three expected synthetic claims against their fixture values, reanalysis, evidence graph, timeline, JSON export, and ledger verification. The case first received MANUAL_REVIEW at score 77, then APPROVE at score 98 after the three claims were checked. The ledger verified. This is one observation on the demo host, not a benchmark or production latency claim. Re-run `python submission/demo_smoke.py` to measure the current machine.

## AI, data, and authorship disclosure

Read [AI and data disclosure](AI_AND_DATA_DISCLOSURE.md) before submitting. It distinguishes default deterministic behavior from optional model use, identifies the synthetic dataset, and marks participant-specific provenance details that only the participant can accurately complete.

## Before submitting

- Confirm the [demo video](https://youtu.be/jY3mYtuTDac) opens without an access request, is no longer than five minutes, and is entered in the submission form.
- Fill in the participant's truthful project-origin, individual-work, and AI-assistance disclosure.
- If enabling Groq or OpenAI, record the exact configured provider/model and actual token usage and request latency returned by the provider. Missing token-usage fields remain unknown; do not estimate them.
- Keep synthetic benchmark claims scoped to the checked-in fixture set. Obtain lawfully usable, human-labeled held-out invoice and outcome data before making real-world quality or impact claims.
