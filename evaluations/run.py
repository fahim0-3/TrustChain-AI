"""Evaluate deterministic policy and contradiction behavior on versioned JSONL."""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app.contradiction_engine import detect
from app.policy_config import load_bundle
from app.policy_engine import evaluate


def main():
    dataset = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "datasets" / "synthetic_v1.jsonl"
    bundle_path = ROOT / "backend" / "policies" / "demo-expense.json"
    if not bundle_path.exists():
        bundle_path = ROOT / "policies" / "demo-expense.json"
    bundle = load_bundle(bundle_path)
    cases = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    outcomes = Counter()
    rows = []
    for case in cases:
        checks = evaluate(bundle, case["claims"])
        contradictions = detect(case["claims"])
        if any(check["action"] == "REJECT" for check in checks):
            predicted = "REJECT"
        elif contradictions or any(check["action"] == "MANUAL_REVIEW" for check in checks) or any(check["missing_evidence"] for check in checks):
            predicted = "MANUAL_REVIEW"
        else:
            predicted = "APPROVE"
        outcomes[(case["expected"], predicted)] += 1
        rows.append({"case_id": case["id"], "expected": case["expected"], "predicted": predicted,
                     "policy_violations": sum(check["action"] == "REJECT" for check in checks),
                     "contradictions": len(contradictions)})
    correct = sum(count for (expected, predicted), count in outcomes.items() if expected == predicted)
    report = {"dataset": dataset.name, "dataset_version": "synthetic_v1", "policy_hash": bundle.content_hash,
              "case_count": len(cases), "accuracy": correct / len(cases) if cases else 0,
              "confusion": {f"{actual}->{predicted}": count for (actual, predicted), count in sorted(outcomes.items())},
              "cases": rows, "scope": "synthetic deterministic policy/contradiction smoke evaluation; not production performance"}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
