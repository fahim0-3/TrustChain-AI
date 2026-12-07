"""Pure dashboard metrics calculations for persisted decisions and outcomes."""
from __future__ import annotations

from typing import Any


def build_dashboard_metrics(reports: list[dict[str, Any]], outcomes: list[dict[str, Any]],
                           case_titles: dict[str, str], ledger: dict[str, Any]) -> dict[str, Any]:
    decision_counts = {name: sum(row["decision"] == name for row in reports)
                       for name in ["APPROVE", "REJECT", "MANUAL_REVIEW"]}
    score_bins = {"below_60": 0, "60_to_79": 0, "80_to_89": 0, "90_to_100": 0}
    policy_violations = 0
    for row in reports:
        score = row["trust_score"]
        bucket = "below_60" if score < 60 else "60_to_79" if score < 80 else "80_to_89" if score < 90 else "90_to_100"
        score_bins[bucket] += 1
        policy_violations += sum(
            check.get("status") == "FAIL" or check.get("action") == "REJECT"
            for check in row.get("report_json", {}).get("policy_checks", [])
        )
    decision_by_id = {row["id"]: row for row in reports}
    verified_outcomes = [outcome for outcome in outcomes if outcome["decision_id"] in decision_by_id]
    matched = sum(decision_by_id[outcome["decision_id"]]["decision"] == outcome["verified_decision"]
                  for outcome in verified_outcomes)
    recent = sorted(reports, key=lambda row: row.get("created_at", ""), reverse=True)[:10]
    recent_decisions = [{"decision_id": row["id"], "case_id": row["case_id"],
                         "case_title": case_titles.get(row["case_id"], "Expense review"),
                         "decision": row["decision"], "trust_score": row["trust_score"],
                         "created_at": row.get("created_at")} for row in recent]
    scored_outcomes = []
    for outcome in verified_outcomes:
        row = decision_by_id[outcome["decision_id"]]
        score = max(0.0, min(1.0, float(row["trust_score"]) / 100))
        scored_outcomes.append((score, float(row["decision"] == outcome["verified_decision"])))
    calibration_bins = []
    for lower, upper, label in ((0, .6, "0–59"), (.6, .8, "60–79"), (.8, .9, "80–89"), (.9, 1.000001, "90–100")):
        selected = [(score, correct) for score, correct in scored_outcomes if lower <= score < upper]
        calibration_bins.append({"range": label, "count": len(selected),
                                 "mean_score": round(sum(score for score, _ in selected) / len(selected), 4)
                                 if selected else None,
                                 "observed_accuracy": round(sum(correct for _, correct in selected) / len(selected), 4)
                                 if selected else None})
    sample_count = len(scored_outcomes)
    calibration = {"sample_count": sample_count, "minimum_sample_count": 20,
                   "status": "measured" if sample_count >= 20 else "insufficient_data",
                   "bins": calibration_bins,
                   "interpretation": "Diagnostics use recorded reviewer outcomes, which may include synthetic exercises. The score is a heuristic; reaching 20 outcomes does not establish calibrated probabilities or real-world accuracy."}
    if sample_count >= 20:
        calibration["brier_score"] = round(sum((score - correct) ** 2 for score, correct in scored_outcomes) / sample_count, 4)
        calibration["expected_calibration_error"] = round(sum(
            bin_row["count"] / sample_count * abs(bin_row["mean_score"] - bin_row["observed_accuracy"])
            for bin_row in calibration_bins if bin_row["count"]), 4)
    else:
        calibration["brier_score"] = None
        calibration["expected_calibration_error"] = None
    return {
        "total_decisions": len(reports), "ledger": ledger, "decision_counts": decision_counts,
        "trust_score_distribution": score_bins, "policy_violations": policy_violations,
        "feedback": {"verified_outcomes": len(verified_outcomes), "matched_predictions": matched,
                     "accuracy_percent": round(100 * matched / len(verified_outcomes), 2) if verified_outcomes else None},
        "confidence_diagnostics": calibration,
        "recent_decisions": recent_decisions,
    }
