"""Measure deterministic component ablations on a versioned synthetic dataset."""
import json
import argparse
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app.contradiction_engine import detect
from app.decision_audit import audit_proposal, calculate_score, decision_gate
from app.policy_config import load_bundle
from app.policy_engine import evaluate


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
    confusion = Counter((row["expected"], row["predicted"]) for row in rows)
    correct = sum(count for (expected, predicted), count in confusion.items() if expected == predicted)
    accuracy = correct / len(rows) if rows else 0.0
    contradiction_scores = binary_metrics(rows, "expected_contradiction", "contradiction_detected")
    policy_scores = binary_metrics(rows, "expected_policy_violation", "policy_violation_detected")
    missing_scores = binary_metrics(rows, "expected_missing_evidence", "missing_evidence_detected")
    policy_availability_scores = binary_metrics(rows, "expected_policy_unavailable", "policy_unavailable_detected")
    citations = [row["citation_id_validity"] for row in rows if row["citation_id_validity"] is not None]
    review_rate = sum(row["predicted"] == "MANUAL_REVIEW" for row in rows) / len(rows) if rows else 0.0
    return {
        "case_count": len(rows), "accuracy": round(accuracy, 4),
        "confusion": {f"{actual}->{predicted}": count for (actual, predicted), count in sorted(confusion.items())},
        "review_rate": round(review_rate, 4),
        "contradiction_detection": contradiction_scores,
        "policy_violation_detection": policy_scores,
        "missing_evidence_detection": missing_scores,
        "policy_unavailable_detection": policy_availability_scores,
        "citation_id_validity": round(sum(citations) / len(citations), 4) if citations else None,
        "median_latency_ms": round(statistics.median(elapsed), 2) if elapsed else 0.0,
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
        })
    return summarize(results, elapsed), results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", type=Path, default=ROOT / "datasets" / "synthetic_v2.jsonl")
    parser.add_argument("--min-accuracy", type=float, default=1.0)
    parser.add_argument("--min-contradiction-recall", type=float, default=1.0)
    arguments = parser.parse_args()
    if not all(0 <= value <= 1 for value in (arguments.min_accuracy, arguments.min_contradiction_recall)):
        parser.error("Evaluation thresholds must be between 0 and 1")
    dataset = arguments.dataset
    bundle_path = ROOT / "backend" / "policies" / "demo-expense.json"
    if not bundle_path.exists():
        bundle_path = ROOT / "policies" / "demo-expense.json"
    bundle = load_bundle(bundle_path)
    cases = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not cases:
        raise SystemExit("Evaluation dataset is empty")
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
        "confusion": full["confusion"],
        "cases": rows_by_config["C_full_deterministic_gate"],
        "configurations": configurations,
        "scope": "synthetic deterministic component ablation; A is policy-only, B adds contradictions, C adds independent audit and trust gate; not a live-LLM or production benchmark",
    }
    report["thresholds"] = {"accuracy": arguments.min_accuracy,
                            "contradiction_recall": arguments.min_contradiction_recall}
    report["passed"] = (full["accuracy"] >= arguments.min_accuracy and
                        full["contradiction_detection"]["recall"] >= arguments.min_contradiction_recall)
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
