"""Explicit live provider check with synthetic evidence only; no database writes."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app.proposal_provider import propose_with_provider
from app.policy_config import load_bundle
from app.policy_engine import evaluate
from app.decision_audit import audit_proposal, calculate_score, decision_gate


def main():
    provider = os.getenv("LLM_PRIMARY_PROVIDER", "none").strip().lower()
    key_name = {"openai": "OPENAI_API_KEY", "groq": "GROQ_API_KEY"}.get(provider)
    if not key_name or not os.getenv(key_name) or not os.getenv("LLM_MODEL"):
        print(json.dumps({"status": "configuration_required", "message":
                          "Configure LLM_PRIMARY_PROVIDER (openai or groq), its API key, and LLM_MODEL before running this live check."}))
        return 2
    bundle_path = ROOT / "backend" / "policies" / "demo-expense.json"
    if not bundle_path.exists():
        bundle_path = ROOT / "policies" / "demo-expense.json"
    bundle = load_bundle(bundle_path)
    claims = [{"claim_id": f"claim-{i}", "evidence_id": "synthetic-invoice",
               "field_name": field, "value": value, "currency": "INR" if field == "amount" else None}
              for i, (field, value) in enumerate([
                  ("amount", "1000.00"), ("vendor", "Synthetic Demo Supplier"), ("invoice_id", "SMOKE-001")])]
    case = {"id": "synthetic-provider-smoke", "documents": [], "claims": claims}
    checks = evaluate(bundle, claims)
    fallback = {"decision": "APPROVE", "rationale": "Synthetic deterministic checks passed.",
                "evidence_ids": ["synthetic-invoice"], "proposal_source": "deterministic-fallback-v1"}
    provider_started = time.perf_counter()
    proposal = propose_with_provider(case, checks, [], [], fallback)
    provider_latency_ms = round((time.perf_counter() - provider_started) * 1000, 2)
    audit = audit_proposal(case, bundle, proposal, checks, [], [])
    score = calculate_score(case, bundle, checks, [], audit, {})
    final, _ = decision_gate(case, checks, [], audit, score)
    passed = (proposal["provider_id"] == provider and audit["verdict"] == "AGREE" and final == "APPROVE")
    print(json.dumps({"status": "passed" if passed else "failed",
                      "provider": proposal["provider_id"], "model": proposal["model_id"],
                      "fallback_reason": proposal.get("provider_fallback_reason"),
                      "provider_run_measurement": {
                          "provider_requested": provider,
                          "provider_used": proposal["provider_id"],
                          "fallback_reason": proposal.get("provider_fallback_reason"),
                          "latency_ms": provider_latency_ms,
                          "token_usage": proposal.get("provider_usage"),
                          "success": passed,
                      },
                      "audit_verdict": audit["verdict"], "final_decision": final,
                      "evidence_ids": proposal["evidence_ids"]}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
