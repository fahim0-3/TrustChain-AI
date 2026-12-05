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

## Independent document evaluation still needed

### Local PDF format check (6 December 2026)

For a labeled PDF/image set, put a `labels.jsonl` file beside the documents. Each line names a relative file and human-checked claims, for example:

```json
{"file":"invoice.pdf","expected_claims":[{"field_name":"vendor","value":"Example Supplier"},{"field_name":"amount","value":"1250.00","currency":"INR"}]}
```

Run `python evaluations/document_files.py path/to/labels.jsonl` in an environment with the backend dependencies and Tesseract installed, or mount that directory into the backend container and run `python /app/evaluations/document_files.py /samples/labels.jsonl`. This scores extraction and OCR from actual file bytes, reports missing and extra facts per file, and keeps these results separate from the decision benchmark. It does not measure API decisions or cited-answer grounding.

Two downloaded, fictional copies of the same invoice (`sample-invoice.pdf` and `sample-scanned-invoice.pdf`) were scored through `document_files.py`. Four visibly labeled fields were checked: supplier, invoice ID, invoice date, and total. The text PDF returned all four; the scanned PDF returned three, missing the total after OCR changed the currency glyphs. The scorer reported **7 true positives, 0 false positives, 1 false negative, and 0.9333 micro F1** across two formats of one synthetic document. This is not two independent invoices or a real-document accuracy estimate. The scanned page had nonempty OCR text and therefore reported extraction status `complete`, even though its amount was missed; that status is not a claim that every fact was read. The missing total must stay missing for human review. These files are local downloads, not checked-in evaluation fixtures.

The checked-in 30-invoice set is synthetic text. Its extraction result does not measure PDF rendering, scans, OCR, or real supplier layouts. To measure those, collect documents you may lawfully use, remove private information where needed, and keep a separate human-checked answer sheet for vendor, invoice ID, total, currency, date, and payment status. Include readable PDFs, scanned PDFs, and ambiguous dates. Record which page supports each label, whether the page was readable, and whether two reviewers agreed on the label. Do not use the same files to change extraction rules and report a held-out score.

Run each file through the actual upload and analysis API. Compare extracted fields with the answer sheet, count false approvals and manual reviews, and report OCR failures separately. Add human-reviewed retrieval and answer-grounding annotations using the formats above. Keep the synthetic benchmark and this independent result separate in the submission; leave real-document metrics unmeasured until the labeled documents exist.

For a local demonstration measurement, run `python submission/demo_smoke.py` after rebuilding the containers and retain its printed timing, date, and environment details. That is one end-to-end synthetic run, not a latency benchmark.
