"""Measure deterministic component ablations on a versioned synthetic dataset."""
import json
import argparse
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
if __package__:
    from .metrics import (classification_metrics, extraction_metrics, grounding_metrics,
                          percentile, provider_metrics, retrieval_metrics)
else:
    from metrics import (classification_metrics, extraction_metrics, grounding_metrics,
                         percentile, provider_metrics, retrieval_metrics)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app.contradiction_engine import detect
from app.decision_audit import audit_proposal, calculate_score, decision_gate
from app.policy_config import load_bundle
from app.policy_engine import evaluate
from app.claim_extraction import extract


def classify_policy(checks: list[dict]) -> str:
    if any(check.get("action") == "REJECT" for check in checks):
        return "REJECT"
    if any(check.get("action") == "MANUAL_REVIEW" or check.get("missing_evidence") for check in checks):
        return "MANUAL_REVIEW"
    return "APPROVE"


def binary_metrics(rows: list[dict], expected_key: str, predicted_key: str) -> dict:
    true_positive = sum(bool(row[expected_key]) and bool(row[predicted_key]) for row in rows)
    false_positive = sum(not bool(row[expected_key]) and bool(row[predicted_key]) for row in rows)
    false_negative = sum(bool(row[expected_key]) and not bool(row[predicted_key]) for row in rows)
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def summarize(rows: list[dict], elapsed: list[float]) -> dict:
    decisions = classification_metrics(rows)
    contradiction_scores = binary_metrics(rows, "expected_contradiction", "contradiction_detected")
    policy_scores = binary_metrics(rows, "expected_policy_violation", "policy_violation_detected")
    missing_scores = binary_metrics(rows, "expected_missing_evidence", "missing_evidence_detected")
    policy_availability_scores = binary_metrics(rows, "expected_policy_unavailable", "policy_unavailable_detected")
    citations = [row["citation_id_validity"] for row in rows if row["citation_id_validity"] is not None]
    citation_coverages = [row["evidence_trace_coverage"] for row in rows if row.get("evidence_trace_coverage") is not None]
    succeeded = sum(row.get("evaluation_status") == "ok" for row in rows)
    return {
        "case_count": len(rows), "accuracy": decisions["accuracy"],
        "macro_f1": decisions["macro_f1"], "per_decision": decisions["per_class"],
        "confusion": decisions["confusion"],
        "false_approval_count": decisions["false_approval_count"],
        "false_approval_rate": decisions["false_approval_rate"],
        "review_rate": decisions["manual_review_rate"],
        "contradiction_detection": contradiction_scores,
        "policy_violation_detection": policy_scores,
        "missing_evidence_detection": missing_scores,
        "policy_unavailable_detection": policy_availability_scores,
        "citation_id_validity": round(sum(citations) / len(citations), 4) if citations else None,
        "evidence_trace_coverage": round(sum(citation_coverages) / len(citation_coverages), 4) if citation_coverages else None,
        "pipeline_success_rate": round(succeeded / len(rows), 4) if rows else 0.0,
        "pipeline_failure_count": len(rows) - succeeded,
        "latency_ms": {"p50": round(percentile(elapsed, .50), 2),
                       "p95": round(percentile(elapsed, .95), 2),
                       "mean": round(statistics.mean(elapsed), 2) if elapsed else 0.0},
        "throughput_cases_per_second": round(1000 / statistics.mean(elapsed), 2) if elapsed and statistics.mean(elapsed) else 0.0,
    }


def run_configuration(cases: list[dict], bundle, configuration: str) -> tuple[dict, list[dict]]:
    results = []
    elapsed = []
    for fixture in cases:
        started = time.perf_counter()
        case = {**fixture, "documents": []}
        checks = evaluate(bundle, case["claims"])
        prior = case.get("prior_invoices", [])
        contradictions = detect(case["claims"], prior) if configuration != "A_policy_only" else []
        missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
        policy_decision = classify_policy(checks)
        if configuration == "C_full_deterministic_gate":
            if policy_decision == "REJECT":
                rationale = "A configured policy has a confirmed reject result."
            elif missing or contradictions or any(check.get("action") == "MANUAL_REVIEW" for check in checks):
                rationale = "Required evidence, consistency, or processing needs human review."
            else:
                rationale = "All available deterministic checks passed."
            evidence_ids = list(dict.fromkeys([claim["evidence_id"] for claim in case["claims"]]))
            proposed = "MANUAL_REVIEW" if contradictions and policy_decision != "REJECT" else policy_decision
            proposal = {"decision": proposed, "rationale": rationale, "evidence_ids": evidence_ids}
            audit = audit_proposal(case, bundle, proposal, checks, contradictions, prior)
            score = calculate_score(case, bundle, checks, contradictions, audit, {})
            predicted, _ = decision_gate(case, checks, contradictions, audit, score)
        elif configuration == "B_policy_plus_contradictions":
            predicted = "REJECT" if policy_decision == "REJECT" else (
                "MANUAL_REVIEW" if contradictions else policy_decision)
        else:
            predicted = policy_decision
        policy_unavailable = fixture.get("policy_bundle_available") is False
        if policy_unavailable:
            # Missing policy configuration must fail closed regardless of the ablation.
            predicted = "MANUAL_REVIEW"
        elapsed.append((time.perf_counter() - started) * 1000)
        known_evidence = {claim["evidence_id"] for claim in case["claims"]}
        results.append({
            "case_id": case["id"], "scenario": case.get("scenario"),
            "expected": case["expected"], "predicted": predicted,
            "evaluation_status": "ok",
            "expected_contradiction": bool(case.get("expected_contradiction")),
            "contradiction_detected": bool(contradictions),
            "expected_policy_violation": bool(case.get("expected_policy_violation")),
            "policy_violation_detected": any(check.get("action") == "REJECT" for check in checks),
            "expected_missing_evidence": bool(case.get("expected_missing_evidence")),
            "missing_evidence_detected": bool(missing),
            "expected_policy_unavailable": bool(fixture.get("expected_policy_unavailable")),
            "policy_unavailable_detected": policy_unavailable,
            "citation_id_validity": (float(set(proposal["evidence_ids"]) <= known_evidence)
                                     if configuration == "C_full_deterministic_gate" else None),
            "evidence_trace_coverage": (
                len(set(proposal["evidence_ids"]) & known_evidence) / len(known_evidence)
                if configuration == "C_full_deterministic_gate" and known_evidence else
                (1.0 if configuration == "C_full_deterministic_gate" else None)),
        })
    return summarize(results, elapsed), results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", type=Path, default=ROOT / "datasets" / "synthetic_v2.jsonl")
    parser.add_argument("--min-accuracy", type=float, default=1.0)
    parser.add_argument("--min-contradiction-recall", type=float, default=1.0)
    parser.add_argument("--min-extraction-f1", type=float, default=1.0)
    parser.add_argument("--max-false-approval-rate", type=float, default=0.0)
    parser.add_argument("--extraction-dataset", type=Path,
                        default=ROOT / "datasets" / "document_extraction_v1.jsonl")
    parser.add_argument("--answer-annotations", type=Path,
                        help="Optional human-reviewed JSONL answer claims with evidence IDs and supported labels")
    parser.add_argument("--provider-runs", type=Path,
                        help="Optional JSONL provider measurements with requested/used provider, fallback, latency, cost, and success")
    parser.add_argument("--retrieval-annotations", type=Path,
                        help="Optional human-labeled JSONL retrieval results with relevant and retrieved evidence IDs")
    parser.add_argument("--retrieval-k", type=int, default=5,
                        help="Fixed cutoff K for retrieval metrics (default: 5)")
    parser.add_argument("--output", type=Path, help="Write the JSON report to this path as well as stdout")
    arguments = parser.parse_args()
    if not all(0 <= value <= 1 for value in (arguments.min_accuracy, arguments.min_contradiction_recall,
                                              arguments.min_extraction_f1, arguments.max_false_approval_rate)):
        parser.error("Evaluation thresholds must be between 0 and 1")
    if arguments.retrieval_k < 1:
        parser.error("--retrieval-k must be at least 1")
    dataset = arguments.dataset
    bundle_path = ROOT / "backend" / "policies" / "demo-expense.json"
    if not bundle_path.exists():
        bundle_path = ROOT / "policies" / "demo-expense.json"
    bundle = load_bundle(bundle_path)
    cases = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not cases:
        raise SystemExit("Evaluation dataset is empty")
    extraction_cases = [json.loads(line) for line in arguments.extraction_dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not extraction_cases:
        raise SystemExit("Document extraction dataset is empty")
    configurations = {}
    rows_by_config = {}
    for name in ["A_policy_only", "B_policy_plus_contradictions", "C_full_deterministic_gate"]:
        configurations[name], rows_by_config[name] = run_configuration(cases, bundle, name)
    full = configurations["C_full_deterministic_gate"]
    report = {
        "dataset": dataset.name,
        "dataset_version": dataset.stem,
        "policy_hash": bundle.content_hash,
        "case_count": len(cases),
        "accuracy": full["accuracy"],
        "decision_safety": {key: full[key] for key in ("accuracy", "macro_f1", "per_decision",
                             "confusion", "false_approval_count", "false_approval_rate", "review_rate")},
        "document_extraction": {
            "dataset": arguments.extraction_dataset.name,
            "dataset_version": arguments.extraction_dataset.stem,
            **extraction_metrics(extraction_cases, extract),
        },
        "confusion": full["confusion"],
        "cases": rows_by_config["C_full_deterministic_gate"],
        "configurations": configurations,
        "scope": "synthetic deterministic component ablation; A is policy-only, B adds contradictions, C adds independent audit and trust gate; not a live-LLM or production benchmark",
        "provider_performance": provider_metrics(
            [json.loads(line) for line in arguments.provider_runs.read_text(encoding="utf-8").splitlines() if line.strip()]
            if arguments.provider_runs else []),
        "retrieval_quality": retrieval_metrics(
            [json.loads(line) for line in arguments.retrieval_annotations.read_text(encoding="utf-8").splitlines() if line.strip()]
            if arguments.retrieval_annotations else [], arguments.retrieval_k),
        "answer_grounding": grounding_metrics(
            [json.loads(line) for line in arguments.answer_annotations.read_text(encoding="utf-8").splitlines() if line.strip()]
        ) if arguments.answer_annotations else {
            "annotated_answer_count": 0, "claim_count": 0, "citation_coverage": None,
            "citation_support_precision": None, "unsupported_claim_rate": None,
            "annotation_source": "not measured; supply human-reviewed --answer-annotations",
        },
    }
    report["thresholds"] = {"accuracy": arguments.min_accuracy,
                            "contradiction_recall": arguments.min_contradiction_recall,
                            "extraction_f1": arguments.min_extraction_f1,
                            "max_false_approval_rate": arguments.max_false_approval_rate}
    report["passed"] = (full["accuracy"] >= arguments.min_accuracy and
                        full["contradiction_detection"]["recall"] >= arguments.min_contradiction_recall and
                        report["document_extraction"]["micro_f1"] >= arguments.min_extraction_f1 and
                        full["false_approval_rate"] <= arguments.max_false_approval_rate)
    serialized = json.dumps(report, indent=2)
    print(serialized)
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(serialized + "\n", encoding="utf-8")
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
