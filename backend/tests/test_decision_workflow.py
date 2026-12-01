import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.decision_workflow import run_proposal
from app.policy_config import load_bundle


BUNDLE = load_bundle(Path("policies/demo-expense.json"))


def case_with(*facts):
    return {
        "id": "case-1",
        "documents": [],
        "claims": [
            {"claim_id": f"claim-{index}", "field_name": field, "value": value, "evidence_id": f"source-{index}"}
            for index, (field, value) in enumerate(facts)
        ],
    }


class DecisionWorkflowTests(unittest.TestCase):
    def run_case(self, case):
        session = MagicMock()
        with patch("app.decision_workflow.SessionLocal", return_value=session), \
             patch("app.decision_workflow.repositories.load_case", return_value=case), \
             patch("app.decision_workflow.repositories.prior_invoice_keys", return_value=[]), \
             patch("app.decision_workflow.repositories.replace_contradictions") as save_contradictions, \
             patch("app.decision_workflow.repositories.save_policy_checks") as save_checks:
            state = run_proposal("case-1", BUNDLE)
        self.assertEqual(state["stages"], ["load_evidence", "validate", "propose"])
        save_contradictions.assert_called_once()
        save_checks.assert_called_once()
        return state

    def test_complete_evidence_proposes_approval_with_sources(self):
        state = self.run_case(case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1")))
        self.assertEqual(state["proposal"]["decision"], "APPROVE")
        self.assertEqual(state["proposal"]["evidence_ids"], ["source-0", "source-1", "source-2"])

    def test_missing_evidence_proposes_review(self):
        state = self.run_case(case_with(("amount", 100)))
        self.assertEqual(state["proposal"]["decision"], "MANUAL_REVIEW")
        self.assertEqual(state["missing_evidence"], ["vendor", "invoice_id"])

    def test_policy_rejection_is_proposed(self):
        state = self.run_case(case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"), ("category", "prohibited")))
        self.assertEqual(state["proposal"]["decision"], "REJECT")
        self.assertTrue(any(check["action"] == "REJECT" for check in state["policy_checks"]))

    def test_unknown_case_stops_before_validation(self):
        session = MagicMock()
        with patch("app.decision_workflow.SessionLocal", return_value=session), \
             patch("app.decision_workflow.repositories.load_case", return_value=None), \
             patch("app.decision_workflow.repositories.replace_contradictions") as save_contradictions:
            with self.assertRaisesRegex(LookupError, "Case not found"):
                run_proposal("missing", BUNDLE)
        save_contradictions.assert_not_called()


if __name__ == "__main__":
    unittest.main()
