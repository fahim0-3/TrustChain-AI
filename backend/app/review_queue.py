"""Explainable risk ranking for the human review worklist."""
from __future__ import annotations

import math
from typing import Any


def calculate_review_priority(decision: str, trust_score: float,
                              report: dict[str, Any]) -> dict[str, Any]:
    """Score review urgency from recorded evidence risks; this is not a fraud score."""
    score = 0
    reasons: list[str] = []

    if decision == "MANUAL_REVIEW":
        score += 20
        reasons.append("The decision gate requires a human review.")

    missing = list(dict.fromkeys(str(item) for item in report.get("missing_evidence", []) if item))
    if missing:
        score += min(25, 12 + 4 * (len(missing) - 1))
        reasons.append(f"Missing required evidence: {', '.join(missing[:5])}.")

    contradictions = [item for item in report.get("contradictions", [])
                      if isinstance(item, dict) and item.get("status", "open") != "resolved"]
    contradiction_points = sum({"high": 22, "medium": 14, "low": 7}.get(
        str(item.get("severity", "")).casefold(), 10) for item in contradictions)
    if contradictions:
        score += min(40, contradiction_points)
        high_count = sum(str(item.get("severity", "")).casefold() == "high" for item in contradictions)
        reasons.append(f"{len(contradictions)} unresolved evidence conflict(s), including {high_count} high severity.")

    audit_verdict = str((report.get("audit") or {}).get("verdict", "UNKNOWN")).upper()
    if audit_verdict != "AGREE":
        score += 18
        reasons.append(f"Independent audit verdict is {audit_verdict.lower().replace('_', ' ')}.")

    breakdown = report.get("score_breakdown") or {}
    threshold = breakdown.get("approve_threshold", 80.0)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        threshold = 80.0
    if trust_score < threshold:
        score += min(15, math.ceil((threshold - trust_score) / 3))
        reasons.append(f"Trust score {trust_score:g} / 100 is below the {threshold:g} / 100 approval threshold.")

    pending_documents = [item for item in report.get("documents", [])
                         if isinstance(item, dict) and item.get("extraction_status") != "complete"]
    if pending_documents:
        score += 15
        reasons.append(f"{len(pending_documents)} document(s) still need successful extraction.")

    workflow_errors = report.get("workflow_errors") or []
    if workflow_errors:
        score += 12
        reasons.append("A decision workflow step reported an error.")

    score = min(score, 100)
    priority = "HIGH" if score >= 50 else "MEDIUM" if score >= 25 else "LOW"
    if not reasons:
        reasons.append("No unresolved evidence or audit risk was recorded.")
    return {"priority_score": score, "priority": priority, "risk_reasons": reasons,
            "missing_evidence": missing, "unresolved_contradictions": len(contradictions),
            "audit_verdict": audit_verdict}
