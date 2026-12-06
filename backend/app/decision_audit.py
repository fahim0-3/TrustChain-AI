"""Independent, deterministic proposal audit and transparent decision gate."""
from __future__ import annotations

import re

from .contradiction_engine import detect
from .policy_config import PolicyBundle
from .policy_engine import evaluate

AUDITOR_VERSION = "independent-auditor-v1"
SCORE_VERSION = "trust-score-v2"
APPROVE_THRESHOLD = 80.0
WEIGHTS = {"completeness": 0.30, "consistency": 0.25, "source_reliability": 0.20,
           "verification": 0.15, "audit_agreement": 0.10}


def unverified_arabic_invoice_claims(case: dict) -> bool:
    """Require source review for Arabic OCR fields, including optional issue dates."""
    return any(
        claim.get("field_name") in {"invoice_id", "date", "amount"}
        and claim.get("verification_status") != "verified"
        and re.search(r"[\u0600-\u06ff]", str(claim.get("text_span") or ""))
        for claim in case["claims"]
    )


def audit_proposal(case: dict, bundle: PolicyBundle, proposal: dict,
                   recorded_checks: list[dict], recorded_contradictions: list[dict],
                   prior_invoices: list[dict]) -> dict:
    """Reconstruct a recommendation from source claims, independent of proposal logic."""
    claims = case["claims"]
    checks = evaluate(bundle, claims)
    contradictions = detect(claims, prior_invoices)
    valid_ids = {claim["evidence_id"] for claim in claims} | {doc["id"] for doc in case["documents"]}
    citations = set(proposal.get("evidence_ids", []))
    findings = []

    if not citations <= valid_ids:
        findings.append("Proposal cites evidence that is not in this case.")
    for expected, recorded in zip(checks, recorded_checks):
        if any(expected[key] != recorded.get(key) for key in ("policy", "status", "action", "required_evidence", "missing_evidence", "invalid_evidence")):
            findings.append(f"Recorded result for policy {expected['policy']} differs from source evidence.")
    if len(checks) != len(recorded_checks):
        findings.append("Recorded policy check count differs from configured policy.")
    if contradictions != recorded_contradictions:
        findings.append("Recorded contradictions differ from source evidence.")

    reject_checks = [check for check in checks if check["action"] == "REJECT"]
    missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
    required_fields = {field for check in checks if check["status"] != "NOT_APPLICABLE"
                       for field in check.get("required_evidence", [])}
    rejected_claims = [claim for claim in claims
                       if claim["field_name"] in required_fields
                       and claim.get("verification_status") == "rejected"]
    unverified_claims = [claim for claim in claims
                         if claim["field_name"] in required_fields
                         and claim.get("verification_status") != "verified"]
    processing_pending = any(doc["extraction_status"] != "complete" for doc in case["documents"])
    unresolved = bool(missing or contradictions or processing_pending or rejected_claims or unverified_claims
                      or unverified_arabic_invoice_claims(case)
                      or any(check["action"] == "MANUAL_REVIEW" for check in checks))
    if reject_checks:
        reconstructed = "REJECT"
        required_ids = {eid for check in reject_checks for eid in check["evidence_ids"]}
    elif unresolved:
        reconstructed = "MANUAL_REVIEW"
        required_ids = set()
    else:
        reconstructed = "APPROVE"
        required_ids = {eid for check in checks for eid in check["evidence_ids"]}
    if not required_ids <= citations:
        findings.append("Proposal omits evidence needed to support its conclusion.")
    if proposal.get("decision") != reconstructed:
        findings.append(f"Source evidence supports {reconstructed}, not the proposed decision.")

    if findings:
        verdict = "DISAGREE"
    elif reconstructed == "MANUAL_REVIEW":
        verdict = "INSUFFICIENT"
        findings.append("Evidence or processing is insufficient for an automatic decision.")
        if rejected_claims:
            findings.append("A reviewer rejected a claim required by the active policy.")
        elif unverified_claims or unverified_arabic_invoice_claims(case):
            findings.append("Required claims must be verified by a reviewer before approval.")
    else:
        verdict = "AGREE"
        findings.append("Independent source checks support the proposed decision.")
    return {"verdict": verdict, "findings": findings,
            "reconstructed_decision": reconstructed,
            "cited_evidence_ids": sorted(required_ids & valid_ids),
            "auditor_version": AUDITOR_VERSION}


def calculate_score(case: dict, bundle: PolicyBundle, checks: list[dict],
                    contradictions: list[dict], audit: dict,
                    reliability_by_source: dict[str, float] | None = None) -> dict:
    """Return a reproducible heuristic score, not a probability."""
    applicable = {check["policy"] for check in checks if check["status"] != "NOT_APPLICABLE"}
    required = {field for rule in bundle.rules if rule.key in applicable for field in rule.required_evidence}
    present = {claim["field_name"] for claim in case["claims"]}
    completeness = len(required & present) / len(required) if required else 1.0
    penalty = sum({"high": 0.5, "medium": 0.25, "low": 0.1}.get(str(item.get("severity", "")).lower(), 0.25)
                  for item in contradictions if item.get("status", "open") != "resolved")
    consistency = max(0.0, 1.0 - penalty)
    reliability_by_source = reliability_by_source or {}
    # Multiple uploads from one registered source must not amplify its voting weight.
    grouped_sources: dict[str, float] = {}
    for claim in case["claims"]:
        key = claim.get("source_id") or claim["evidence_id"]
        value = reliability_by_source.get(claim["evidence_id"], 0.9)
        grouped_sources[key] = min(grouped_sources.get(key, value), value)
    source_reliability = sum(grouped_sources.values()) / len(grouped_sources) if grouped_sources else 0.9
    critical = [claim for claim in case["claims"] if claim["field_name"] in required]
    verification = sum(claim.get("verification_status") == "verified" for claim in critical) / len(critical) if critical else 0.0
    audit_agreement = {"AGREE": 1.0, "INSUFFICIENT": 0.4, "DISAGREE": 0.0}.get(audit["verdict"], 0.0)
    components = {"completeness": completeness, "consistency": consistency,
                  "source_reliability": source_reliability, "verification": verification,
                  "audit_agreement": audit_agreement}
    score = round(100 * max(0.0, min(1.0, sum(WEIGHTS[key] * value for key, value in components.items()))), 2)
    return {"score": score, "components": components, "weights": WEIGHTS,
            "source_reliability_inputs": grouped_sources,
            "approve_threshold": APPROVE_THRESHOLD, "version": SCORE_VERSION,
            "interpretation": "heuristic, not calibrated probability"}


def decision_gate(case: dict, checks: list[dict], contradictions: list[dict],
                  audit: dict, score: dict) -> tuple[str, list[str]]:
    if any(doc["extraction_status"] != "complete" for doc in case["documents"]):
        return "MANUAL_REVIEW", ["Document extraction is incomplete or failed."]
    if any(check["action"] == "REJECT" for check in checks):
        return "REJECT", ["A configured policy rejected the claim."]
    if any(claim.get("verification_status") == "rejected" for claim in case["claims"]):
        return "MANUAL_REVIEW", ["A reviewer rejected an evidence claim; correct or replace it before approval."]
    required_fields = {field for check in checks if check["status"] != "NOT_APPLICABLE"
                       for field in check.get("required_evidence", [])}
    if any(claim["field_name"] in required_fields and claim.get("verification_status") != "verified"
           for claim in case["claims"]):
        return "MANUAL_REVIEW", ["A reviewer must verify each required claim against its source before approval."]
    if unverified_arabic_invoice_claims(case):
        return "MANUAL_REVIEW", ["Verify Arabic invoice numbers, dates, and totals against the original document before approval."]
    missing = [field for check in checks for field in check["missing_evidence"]]
    if missing or any(check["action"] == "MANUAL_REVIEW" for check in checks):
        return "MANUAL_REVIEW", ["Required evidence or a policy check needs review."]
    if any(item.get("status", "open") != "resolved" and item.get("severity", "").lower() == "high" for item in contradictions):
        return "MANUAL_REVIEW", ["A high severity contradiction is unresolved."]
    if contradictions:
        return "MANUAL_REVIEW", ["Evidence contains an unresolved contradiction."]
    if audit["verdict"] != "AGREE":
        return "MANUAL_REVIEW", ["Independent audit did not confirm the proposal."]
    if score["score"] < score["approve_threshold"]:
        return "MANUAL_REVIEW", ["Trust score is below the approval threshold."]
    return "APPROVE", ["Required evidence, policy checks, and independent audit passed."]
