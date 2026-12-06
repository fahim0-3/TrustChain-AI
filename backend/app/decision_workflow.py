"""Bounded evidence-to-decision graph with independent audit and final gate."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .database import SessionLocal
from . import repositories
from .contradiction_engine import detect
from .policy_engine import evaluate
from .policy_config import PolicyBundle
from .decision_audit import audit_proposal, calculate_score, decision_gate, unverified_arabic_invoice_claims
from .proposal_provider import propose_with_provider
from .observability import log_event

WORKFLOW_VERSION = "decision-audit-v4"


class DecisionState(TypedDict, total=False):
    case_id: str
    case: dict[str, Any]
    contradictions: list[dict]
    policy_checks: list[dict]
    missing_evidence: list[str]
    proposal: dict[str, Any]
    stages: list[str]
    errors: list[str]
    prior_invoices: list[dict]
    audit: dict[str, Any]
    score_breakdown: dict[str, Any]
    final_decision: str
    reasons: list[str]
    stage_timings: list[dict[str, Any]]
    reliability: dict[str, float]


def create_workflow(bundle: PolicyBundle, owner_user_id: str | None = None):
    def load_evidence(state: DecisionState) -> dict:
        with SessionLocal() as db:
            case = repositories.load_case(db, state["case_id"])
        if case is None:
            raise LookupError("Case not found")
        return {"case": case, "stages": ["load_evidence"]}

    def validate(state: DecisionState) -> dict:
        with SessionLocal() as db:
            prior_invoices = repositories.prior_invoice_keys(db, state["case_id"], owner_user_id)
            contradictions = detect(state["case"]["claims"], prior_invoices)
            repositories.replace_contradictions(db, state["case_id"], contradictions)
            checks = evaluate(bundle, state["case"]["claims"])
            repositories.save_policy_checks(db, state["case_id"], bundle, checks)
        missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
        return {"contradictions": contradictions, "policy_checks": checks, "missing_evidence": missing,
                "prior_invoices": prior_invoices, "stages": state["stages"] + ["validate"]}

    def propose(state: DecisionState) -> dict:
        checks = state["policy_checks"]
        documents = state["case"]["documents"]
        processing_pending = any(doc["extraction_status"] != "complete" for doc in documents)
        required_fields = {field for check in checks if check["status"] != "NOT_APPLICABLE"
                           for field in check.get("required_evidence", [])}
        verification_pending = any(
            claim["field_name"] in required_fields and claim.get("verification_status") != "verified"
            for claim in state["case"]["claims"]
        )
        if any(check["action"] == "REJECT" for check in checks):
            recommendation = "REJECT"
            rationale = "A configured policy has a confirmed reject result."
        elif (state["missing_evidence"] or state["contradictions"] or processing_pending
              or verification_pending or unverified_arabic_invoice_claims(state["case"])
              or any(check["action"] == "MANUAL_REVIEW" for check in checks)):
            recommendation = "MANUAL_REVIEW"
            rationale = "Required evidence, consistency, or processing needs human review."
        else:
            recommendation = "APPROVE"
            rationale = "All available deterministic checks passed with sufficient extracted evidence."
        evidence_ids = list(dict.fromkeys([claim["evidence_id"] for claim in state["case"]["claims"]] + [doc["id"] for doc in documents]))
        fallback = {"decision": recommendation, "rationale": rationale,
                    "evidence_ids": evidence_ids, "proposal_source": "deterministic-fallback-v1"}
        proposal = propose_with_provider(state["case"], checks, state["contradictions"],
                                         state["missing_evidence"], fallback)
        return {"proposal": proposal, "stages": state["stages"] + ["propose"]}

    def independent_audit(state: DecisionState) -> dict:
        try:
            audit = audit_proposal(state["case"], bundle, state["proposal"], state["policy_checks"],
                                   state["contradictions"], state["prior_invoices"])
            errors = state["errors"]
        except Exception:
            audit = {"verdict": "INSUFFICIENT", "findings": ["Independent audit failed; manual review required."],
                     "reconstructed_decision": "MANUAL_REVIEW", "cited_evidence_ids": [],
                     "auditor_version": "independent-auditor-v1"}
            errors = state["errors"] + ["independent_audit_failed"]
        return {"audit": audit, "errors": errors, "stages": state["stages"] + ["independent_audit"]}

    def score(state: DecisionState) -> dict:
        source_ids = {claim["evidence_id"] for claim in state["case"]["claims"]}
        reliability = {}
        try:
            with SessionLocal() as db:
                reliability = repositories.source_reliability(db, source_ids)
            breakdown = calculate_score(state["case"], bundle, state["policy_checks"],
                                        state["contradictions"], state["audit"], reliability)
            errors = state["errors"]
        except Exception:
            breakdown = {"score": 0.0, "components": {}, "weights": {}, "approve_threshold": 80.0,
                         "version": "trust-score-v1", "interpretation": "score unavailable; manual review required"}
            errors = state["errors"] + ["score_failed"]
        return {"score_breakdown": breakdown, "reliability": reliability, "errors": errors, "stages": state["stages"] + ["calculate_score"]}

    def gate(state: DecisionState) -> dict:
        if state["errors"]:
            decision, reasons = "MANUAL_REVIEW", ["A decision processing step failed; manual review required."]
        else:
            decision, reasons = decision_gate(state["case"], state["policy_checks"],
                                              state["contradictions"], state["audit"], state["score_breakdown"])
        return {"final_decision": decision, "reasons": reasons, "stages": state["stages"] + ["decision_gate"]}

    def instrument_stage(name: str, function):
        def run(state: DecisionState) -> dict:
            started_at = time.perf_counter()
            started_iso = datetime.now(timezone.utc).isoformat()
            try:
                result = function(state)
            except Exception as error:
                duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
                log_event(40, "decision.workflow.stage_failed", stage=name,
                          case_id=state.get("case_id"), error_class=type(error).__name__,
                          duration_ms=duration_ms)
                raise
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            degraded = bool(set(result.get("errors", [])) - set(state.get("errors", [])))
            timing = {"stage": name, "started_at": started_iso,
                      "duration_ms": duration_ms, "status": "degraded" if degraded else "completed"}
            log_event(30 if degraded else 20, "decision.workflow.stage_degraded" if degraded else "decision.workflow.stage_completed", stage=name,
                      case_id=state.get("case_id"), duration_ms=duration_ms)
            return {**result, "stage_timings": state.get("stage_timings", []) + [timing]}
        return run

    graph = StateGraph(DecisionState)
    graph.add_node("load_evidence", instrument_stage("load_evidence", load_evidence))
    graph.add_node("validate", instrument_stage("validate", validate))
    graph.add_node("propose", instrument_stage("propose", propose))
    graph.add_node("independent_audit", instrument_stage("independent_audit", independent_audit))
    graph.add_node("calculate_score", instrument_stage("calculate_score", score))
    graph.add_node("decision_gate", instrument_stage("decision_gate", gate))
    graph.add_edge(START, "load_evidence")
    graph.add_edge("load_evidence", "validate")
    graph.add_edge("validate", "propose")
    graph.add_edge("propose", "independent_audit")
    graph.add_edge("independent_audit", "calculate_score")
    graph.add_edge("calculate_score", "decision_gate")
    graph.add_edge("decision_gate", END)
    return graph.compile()


def run_decision(case_id: str, bundle: PolicyBundle, owner_user_id: str | None = None) -> DecisionState:
    started_at = time.perf_counter()
    state = create_workflow(bundle, owner_user_id).invoke({"case_id": case_id, "stages": [], "errors": [], "stage_timings": []}, config={"recursion_limit": 12})
    log_event(20, "decision.workflow.completed", case_id=case_id,
              decision=state.get("final_decision"),
              duration_ms=round((time.perf_counter() - started_at) * 1000, 2),
              stage_count=len(state.get("stage_timings", [])))
    return state
