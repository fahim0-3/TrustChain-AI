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
    return {
        "total_decisions": len(reports), "ledger": ledger, "decision_counts": decision_counts,
        "trust_score_distribution": score_bins, "policy_violations": policy_violations,
        "feedback": {"verified_outcomes": len(verified_outcomes), "matched_predictions": matched,
                     "accuracy_percent": round(100 * matched / len(verified_outcomes), 2) if verified_outcomes else None},
        "recent_decisions": recent_decisions,
    }
