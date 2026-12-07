# AI and data disclosure

## AI components

| Component | Current behavior | Model/provider details |
| --- | --- | --- |
| Document text | Text extraction from text, CSV, JSON, and PDFs; PyMuPDF reads PDF pages; Tesseract OCR handles scanned PDF pages and PNG/JPEG images. | OCR runs locally in the backend container. No GPU is used. |
| Evidence retrieval | Lexical PostgreSQL full-text search plus 384-dimensional vectors in pgvector when embeddings are available. The application falls back to lexical retrieval if embedding setup fails. | FastEmbed default: `sentence-transformers/all-MiniLM-L6-v2`. No fine-tuning or project training. |
| Decision proposal | A bounded LangGraph workflow proposes from normalized claims and deterministic findings. | Provider routing defaults to `auto`: use Groq when `GROQ_API_KEY` is configured, otherwise OpenAI when `OPENAI_API_KEY` is configured, otherwise use the deterministic path. An explicit `LLM_MODEL` is required for OpenAI; Groq defaults to `openai/gpt-oss-20b`. Neither hosted provider is required for the deterministic evaluation. |
| Independent audit and decision gate | The auditor reconstructs support from persisted claims and checks citations, policy findings, and contradictions. Deterministic policy and the final gate remain authoritative even when an LLM proposal is enabled. | Trust score is a heuristic. It is not presented as a calibrated probability. |
| Claim review | A reviewer compares each extracted fact with its retained source excerpt and marks it verified, rejected, or unreviewed. Applying changed statuses creates a new decision snapshot; older snapshots are preserved. | Review status is human-entered. Accounts have configured usernames and roles; demo accounts share a synthetic organization. The local demo uses known synthetic fixture values. |
| Outcome learning | A reviewer records the outcome and, when incorrect, may attribute the error to cited evidence. High-confidence source attribution updates the issuer's reliability input for future decisions. | Human-confirmed input is required; the system does not autonomously infer source blame. |

## Data and evaluation

- `datasets/synthetic_v2.jsonl` contains 100 generated synthetic decision cases. `datasets/generate_cases.py` regenerates it.
- The fixture data does not contain real customer or supplier records. Use only synthetic examples in a public recording.
- No model training or fine-tuning occurs. Training time is not applicable.
- With no provider key configured, `auto` routes to the deterministic provider and external LLM token use is **0**. The four guided demo scenarios (clean invoice, payment conflict, missing evidence, and prompt injection) do not require a hosted model.
- The proposal adapter stores provider-reported input, output, and total token counts when returned. Some responses may omit usage; those values remain unknown. Record exact model, actual token usage, latency, and date in the final submission when a hosted provider is enabled. Do not estimate or invent usage.
- The evaluator reports a 0.04 ms median for the narrow in-process deterministic fixture path. That figure excludes HTTP, database, OCR, embedding downloads, and browser rendering; it is not application end-to-end latency. One local end-to-end smoke run measured 2.2 seconds for authentication, upload, analysis, three synthetic claim reviews, reanalysis, graph, timeline, JSON export, and ledger verification. It is a single run on the demo host, not a performance benchmark. Run `python submission/demo_smoke.py` to measure the current machine.

## Third-party tools and project origin

- External technologies include FastAPI, React, LangGraph, PostgreSQL/pgvector, FastEmbed and its named model, PyMuPDF, Tesseract, and Docker. S3-compatible storage is optional. Groq and OpenAI are optional proposal providers and neither was configured for the deterministic evaluation. The provider auto-routing behavior does not mean a hosted model was used or verified in the demo run.
- OpenAI Codex assisted with code, documentation, and submission-material updates. The participant must review the implementation, understand it, and disclose AI assistance in the form required by SNH'26.
- The repository contains project work that predates this submission-pack update. Before submitting, the participant must accurately describe what existed before the hackathon, what they personally changed during the event, and any third-party code or assets they reused. Do not state that all code was created during the hackathon unless that is accurate.
- SNH'26 is an individual-participation event. The registered participant should make the final submission and confirm that their work and declarations comply with the [official rules](https://snh.hiringspectov.com/rules/).
