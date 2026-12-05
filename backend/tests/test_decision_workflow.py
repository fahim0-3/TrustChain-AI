import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.decision_workflow import run_decision
from app.policy_config import load_bundle


BUNDLE = load_bundle(Path("policies/demo-expense.json"))


def case_with(*facts):
    return {
        "id": "case-1",
        "documents": [],
        "claims": [
            {"claim_id": f"claim-{index}", "field_name": field, "value": value, "currency": "INR" if field in {"amount", "payment_amount"} else None, "evidence_id": f"source-{index}", "verification_status": "verified"}
            for index, (field, value) in enumerate(facts)
        ],
    }


class DecisionWorkflowTests(unittest.TestCase):
    def run_case(self, case, provider="none"):
        session = MagicMock()
        with patch.dict("os.environ", {"LLM_PRIMARY_PROVIDER": provider}), \
             patch("app.decision_workflow.SessionLocal", return_value=session), \
             patch("app.decision_workflow.repositories.load_case", return_value=case), \
             patch("app.decision_workflow.repositories.prior_invoice_keys", return_value=[]), \
             patch("app.decision_workflow.repositories.replace_contradictions") as save_contradictions, \
             patch("app.decision_workflow.repositories.save_policy_checks") as save_checks, \
             patch("app.decision_workflow.repositories.source_reliability", return_value={}):
            state = run_decision("case-1", BUNDLE)
        self.assertEqual(state["stages"], ["load_evidence", "validate", "propose", "independent_audit", "calculate_score", "decision_gate"])
        self.assertEqual([item["stage"] for item in state["stage_timings"]], state["stages"])
        self.assertTrue(all(item["status"] in {"completed", "degraded"} and item["duration_ms"] >= 0
                            for item in state["stage_timings"]))
        save_contradictions.assert_called_once()
        save_checks.assert_called_once()
        return state

    def test_complete_evidence_proposes_approval_with_sources(self):
        state = self.run_case(case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1")))
        self.assertEqual(state["proposal"]["decision"], "APPROVE")
        self.assertEqual(state["final_decision"], "APPROVE")
        self.assertEqual(state["audit"]["verdict"], "AGREE")
        self.assertEqual(state["score_breakdown"]["score"], 98.0)
        self.assertEqual(state["proposal"]["evidence_ids"], ["source-0", "source-1", "source-2"])

    def test_unverified_required_claims_propose_review_without_audit_disagreement(self):
        case = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"))
        for claim in case["claims"]:
            claim["verification_status"] = "unverified"
        state = self.run_case(case)
        self.assertEqual(state["proposal"]["decision"], "MANUAL_REVIEW")
        self.assertEqual(state["final_decision"], "MANUAL_REVIEW")
        self.assertEqual(state["audit"]["verdict"], "INSUFFICIENT")
        self.assertEqual(state["score_breakdown"]["score"], 77.0)

    def test_missing_evidence_proposes_review(self):
        state = self.run_case(case_with(("amount", 100)))
        self.assertEqual(state["proposal"]["decision"], "MANUAL_REVIEW")
        self.assertEqual(state["final_decision"], "MANUAL_REVIEW")
        self.assertEqual(state["missing_evidence"], ["vendor", "invoice_id"])

    def test_policy_rejection_is_proposed(self):
        state = self.run_case(case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"), ("category", "prohibited")))
        self.assertEqual(state["proposal"]["decision"], "REJECT")
        self.assertEqual(state["final_decision"], "REJECT")
        self.assertTrue(any(check["action"] == "REJECT" for check in state["policy_checks"]))

    def test_workflow_routes_review_and_reject_without_provider_request(self):
        with patch("app.proposal_provider.urlopen") as request:
            review = self.run_case(case_with(("amount", 100)), provider="groq")
            reject = self.run_case(case_with(("amount", 100), ("vendor", "Acme"),
                                             ("invoice_id", "INV-1"), ("category", "prohibited")),
                                   provider="groq")
        request.assert_not_called()
        self.assertEqual(review["proposal"]["provider_fallback_reason"], "routed_manual_review")
        self.assertEqual(reject["proposal"]["provider_fallback_reason"], "routed_confirmed_reject")
        self.assertEqual(review["final_decision"], "MANUAL_REVIEW")
        self.assertEqual(reject["final_decision"], "REJECT")

    def test_auditor_failure_fails_closed(self):
        case = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"))
        with patch("app.decision_workflow.audit_proposal", side_effect=RuntimeError("provider failed")):
            state = self.run_case(case)
        self.assertEqual(state["final_decision"], "MANUAL_REVIEW")
        self.assertEqual(state["audit"]["verdict"], "INSUFFICIENT")
        self.assertEqual(state["errors"], ["independent_audit_failed"])
        timing = next(item for item in state["stage_timings"] if item["stage"] == "independent_audit")
        self.assertEqual(timing["status"], "degraded")

    def test_unknown_case_stops_before_validation(self):
        session = MagicMock()
        with patch("app.decision_workflow.SessionLocal", return_value=session), \
             patch("app.decision_workflow.repositories.load_case", return_value=None), \
             patch("app.decision_workflow.repositories.replace_contradictions") as save_contradictions:
            with self.assertRaisesRegex(LookupError, "Case not found"):
                run_decision("missing", BUNDLE)
        save_contradictions.assert_not_called()


if __name__ == "__main__":
    unittest.main()
