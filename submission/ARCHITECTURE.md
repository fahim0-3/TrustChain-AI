# TrustChain AI architecture

```mermaid
flowchart LR
  U[Reviewer] --> UI[React + TypeScript workspace]
  UI --> API[FastAPI authenticated API]
  API --> AUTH[Role and organization authorization]
  AUTH --> RATE[Shared PostgreSQL production rate limit]
  API --> LEDGER[Per-organization hash-linked audit ledger]
  API --> ING[Document intake and extraction]
  ING -->|PDF text| PDF[PyMuPDF]
  ING -->|scanned pages and images| OCR[Tesseract OCR]
  ING --> NORM[Normalized source-linked claims]
  NORM --> RET[Lexical + vector retrieval]
  RET --> PG[(PostgreSQL + pgvector)]
  NORM --> WF[Bounded LangGraph workflow]
  PG --> WF
  WF --> POL[Deterministic policy and contradiction checks]
  WF --> PROP[Deterministic proposal or optional Groq/OpenAI proposer]
  POL --> AUD[Independent audit and heuristic score]
  PROP --> AUD
  AUD --> GATE[Deterministic final gate]
  GATE --> OUT[Decision report + evidence graph]
  OUT --> PG
  OUT --> LEDGER
  REVIEW --> CLAIMREVIEW[Source-linked claim verification]
  CLAIMREVIEW -->|new immutable snapshot| WF
  CLAIMREVIEW --> LEDGER
  REVIEW[Verified reviewer outcome] --> LEARN[Evidence-linked attribution and reliability]
  LEARN --> PG
  REVIEW --> REPLAY[Counterfactual replay from saved snapshot]
  REPLAY --> WF
```

## Decision record

The stored report captures the final and proposed decisions, cited evidence, policy checks, contradictions, missing evidence, independent audit findings, score components, workflow stages, and provider metadata, including actual token usage when the provider returns it. The graph projects source documents, claims, policies, findings, audits, outcomes, attributions, and replay lineage. JSON export preserves a machine-readable trace; a printable decision passport packages the case explanation and provenance; append-only ledger events are hash chained and can be verified.

## Trust boundary

Uploaded text is untrusted evidence. When configured, the optional model receives normalized claims and deterministic findings, not raw document text. Model output must satisfy a strict schema and cite evidence from the case. The independent auditor and deterministic final gate remain in control. Configured accounts have submitter, reviewer, or admin roles and belong to an organization; submitters are limited to their own cases and reviewers/admins to their organization. Production request limits are stored in PostgreSQL and shared across workers. Uvicorn accepts forwarded client addresses only from the fixed frontend proxy on the Compose network. Account lifecycle and tenant-specific policy administration are deployment-managed.
