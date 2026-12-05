# TrustChain evaluation

## Run the deterministic benchmark

From the repository root, run:

```powershell
docker compose run --build --rm --no-deps backend python /app/evaluations/run.py
```

The JSON report includes:

- **Decision safety:** three-class confusion matrix, per-decision precision/recall/F1, macro-F1, false-approval count/rate, and manual-review rate.
- **Validation:** contradiction, policy-violation, missing-evidence, and policy-unavailable precision/recall/F1.
- **Extraction:** exact fact-set accuracy plus micro and per-field precision/recall/F1 using `datasets/document_extraction_v1.jsonl`.
- **Evidence trace:** citation ID validity and evidence trace coverage. These verify that citations resolve to known case evidence; they do not prove the cited text semantically supports a natural-language statement.
- **Retrieval quality:** optional human-labeled precision@k, recall@k, F1@k, hit rate, and mean reciprocal rank. It is reported as unmeasured until `--retrieval-annotations` is supplied.
- **Pipeline runtime:** success rate, p50/p95/mean latency, throughput, and failure count for the deterministic synthetic evaluation.

The existing `datasets/synthetic_v2.jsonl` is a labeled 100-case rules benchmark. The extraction fixtures are synthetic text invoices and cover the parser's supported fields. These scores do not represent OCR/scanned-document accuracy, real-world layout performance, or production accuracy. The deterministic run makes no provider calls, so provider fallback rate and model-answer faithfulness are reported as unmeasured unless their annotation files are supplied.

## Human-reviewed answer grounding

Create JSONL records with one row per evaluated answer. Label each factual answer claim against its cited source; use human review rather than asking the model to score itself. If running in Docker, place the file in the repository first and pass its container path, such as `/app/datasets/answer_annotations.jsonl`.

```json
{"case_id":"decision-id","claims":[{"text":"The invoice amount is INR 1250.00.","evidence_ids":["document-id"],"supported":true},{"text":"The vendor was independently verified.","evidence_ids":[],"supported":false}]}
```

Run with `--answer-annotations /app/datasets/answer_annotations.jsonl`. The report calculates citation coverage, citation support precision, and unsupported-claim rate. A claim without a supporting citation can still be marked supported if independently verified, but it does not count toward citation coverage or citation support precision.

## Provider performance records

For measured hosted-provider runs, supply one JSONL row per call to `--provider-runs` (use the container path when running in Docker):

```json
{"provider_requested":"groq","provider_used":"groq","fallback_reason":null,"latency_ms":834,"cost_usd":0.0,"success":true,"token_usage":{"input_tokens":210,"output_tokens":44,"total_tokens":254}}
```

The report groups calls by requested provider and calculates call count, success/fallback rates, p50/p95 latency, reported tokens, and supplied cost. `evaluations/provider_smoke.py` emits a `provider_run_measurement` record with actual usage returned by the provider when available. Missing usage remains unknown; it is never estimated. Keep one record per call. The offline deterministic benchmark does not call a hosted model and does not estimate model cost or quality.

## Evidence retrieval quality

Create one JSONL row per retrieval query, using evidence IDs judged relevant by a human and the ordered IDs returned by the retrieval path:

```json
{"case_id":"case-001","relevant_evidence_ids":["document-a-chunk-2","document-b-chunk-1"],"retrieved_evidence_ids":["document-a-chunk-2","document-x-chunk-3"]}
```

Run `python evaluations/run.py --retrieval-annotations datasets/retrieval_annotations.jsonl --retrieval-k 5`. In Docker, mount the annotation file in the repository and use its `/app/...` path. Precision@k, recall@k, and F1@k are macro-averaged per query at the fixed cutoff. Results use up to the first k unique ranked IDs; precision divides by k even when fewer than k results are returned. The labels must be independently reviewed. An empty relevant set counts as recall 1 only when retrieval is also being evaluated against a query with no relevant evidence; exclude such queries if that is not your benchmark convention.

## Confidence diagnostics

The workspace compares the heuristic score with reviewer-verified outcomes. Brier score and expected calibration error are shown only after 20 matched outcomes; below that, the API returns `insufficient_data` and leaves both values null. The score is still explicitly a heuristic, not a probability. These workspace diagnostics are descriptive and do not replace a held-out calibration benchmark.

## Thresholds

The evaluator gates accuracy, contradiction recall, extraction F1, and false-approval rate. Defaults require 100% accuracy/recall/F1 and zero false approvals on these deterministic fixtures. Override them with `--min-accuracy`, `--min-contradiction-recall`, `--min-extraction-f1`, and `--max-false-approval-rate` when scoring another compatible dataset. Optional answer-grounding, retrieval, and provider measurements are descriptive and do not affect the deterministic pass gate.
