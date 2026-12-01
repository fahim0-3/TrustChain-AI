"""Bounded evidence-to-proposal graph. Final audit and gate are separate stages."""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .database import SessionLocal
from . import repositories
from .contradiction_engine import detect
from .policy_engine import evaluate
from .policy_config import PolicyBundle

WORKFLOW_VERSION = "decision-proposal-v1"


class DecisionState(TypedDict, total=False):
    case_id: str
    case: dict[str, Any]
    contradictions: list[dict]
    policy_checks: list[dict]
    missing_evidence: list[str]
    proposal: dict[str, Any]
    stages: list[str]
    errors: list[str]


def create_workflow(bundle: PolicyBundle):
    def load_evidence(state: DecisionState) -> dict:
        with SessionLocal() as db:
            case = repositories.load_case(db, state["case_id"])
        if case is None:
            raise LookupError("Case not found")
        return {"case": case, "stages": ["load_evidence"]}

    def validate(state: DecisionState) -> dict:
        with SessionLocal() as db:
            contradictions = detect(state["case"]["claims"], repositories.prior_invoice_keys(db, state["case_id"]))
            repositories.replace_contradictions(db, state["case_id"], contradictions)
            checks = evaluate(bundle, state["case"]["claims"])
            repositories.save_policy_checks(db, state["case_id"], bundle, checks)
        missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
        return {"contradictions": contradictions, "policy_checks": checks, "missing_evidence": missing, "stages": state["stages"] + ["validate"]}

    def propose(state: DecisionState) -> dict:
        checks = state["policy_checks"]
        documents = state["case"]["documents"]
        processing_pending = any(doc["extraction_status"] != "complete" for doc in documents)
        if any(check["action"] == "REJECT" for check in checks):
            recommendation = "REJECT"
            rationale = "A configured policy has a confirmed reject result."
        elif state["missing_evidence"] or state["contradictions"] or processing_pending or any(check["action"] == "MANUAL_REVIEW" for check in checks):
            recommendation = "MANUAL_REVIEW"
            rationale = "Required evidence, consistency, or processing needs human review."
        else:
            recommendation = "APPROVE"
            rationale = "All available deterministic checks passed with sufficient extracted evidence."
        evidence_ids = list(dict.fromkeys([claim["evidence_id"] for claim in state["case"]["claims"]] + [doc["id"] for doc in documents]))
        return {"proposal": {"decision": recommendation, "rationale": rationale, "evidence_ids": evidence_ids, "proposal_source": "deterministic-fallback-v1"}, "stages": state["stages"] + ["propose"]}

    graph = StateGraph(DecisionState)
    graph.add_node("load_evidence", load_evidence)
    graph.add_node("validate", validate)
    graph.add_node("propose", propose)
    graph.add_edge(START, "load_evidence")
    graph.add_edge("load_evidence", "validate")
    graph.add_edge("validate", "propose")
    graph.add_edge("propose", END)
    return graph.compile()


def run_proposal(case_id: str, bundle: PolicyBundle) -> DecisionState:
    return create_workflow(bundle).invoke({"case_id": case_id, "stages": [], "errors": []}, config={"recursion_limit": 8})
