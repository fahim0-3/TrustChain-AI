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
{"provider_requested":"groq","provider_used":"groq","fallback_reason":null,"latency_ms":834,"cost_usd":0.0,"success":true}
```

The report calculates call count, fallback rate, success rate, p50/p95 latency, and total supplied cost. `evaluations/provider_smoke.py` now emits a `provider_run_measurement` record that can be retained as one JSONL row per call. These measurements must come from the actual provider call; the offline deterministic benchmark does not estimate model cost or quality.

## Thresholds

The evaluator gates accuracy, contradiction recall, extraction F1, and false-approval rate. Defaults require 100% accuracy/recall/F1 and zero false approvals on these deterministic fixtures. Override them with `--min-accuracy`, `--min-contradiction-recall`, `--min-extraction-f1`, and `--max-false-approval-rate` when scoring another compatible dataset. The trust score itself remains a heuristic; confidence calibration should wait until there are enough verified outcomes to compare score bands with actual correctness.
