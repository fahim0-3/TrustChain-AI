import unittest
from pathlib import Path

from app.decision_audit import audit_proposal, calculate_score, decision_gate
from app.policy_config import load_bundle
from app.policy_engine import evaluate


BUNDLE = load_bundle(Path("policies/demo-expense.json"))


def case_with(*facts, documents=None):
    return {"documents": documents or [], "claims": [
        {"claim_id": f"claim-{index}", "field_name": field, "value": value, "currency": "INR" if field in {"amount", "payment_amount"} else None,
         "evidence_id": f"source-{index}", "verification_status": "unverified"}
        for index, (field, value) in enumerate(facts)]}


class DecisionAuditTests(unittest.TestCase):
    def setUp(self):
        self.case = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"))
        for claim in self.case["claims"]:
            claim["verification_status"] = "verified"
        self.checks = evaluate(BUNDLE, self.case["claims"])
        self.proposal = {"decision": "APPROVE", "evidence_ids": ["source-0", "source-1", "source-2"]}

    def test_auditor_reconstructs_support_and_catches_bad_citations(self):
        audit = audit_proposal(self.case, BUNDLE, self.proposal, self.checks, [], [])
        self.assertEqual(audit["verdict"], "AGREE")
        unsupported = {**self.proposal, "evidence_ids": ["source-0", "invented"]}
        audit = audit_proposal(self.case, BUNDLE, unsupported, self.checks, [], [])
        self.assertEqual(audit["verdict"], "DISAGREE")
        self.assertTrue(any("not in this case" in finding for finding in audit["findings"]))

    def test_auditor_catches_policy_result_mismatch(self):
        tampered = [{**self.checks[0], "status": "FAIL"}, *self.checks[1:]]
        audit = audit_proposal(self.case, BUNDLE, self.proposal, tampered, [], [])
        self.assertEqual(audit["verdict"], "DISAGREE")

    def test_score_components_and_threshold(self):
        audit = {"verdict": "AGREE"}
        score = calculate_score(self.case, BUNDLE, self.checks, [], audit)
        self.assertEqual(score["score"], 98.0)
        self.assertEqual(score["components"]["verification"], 1.0)
        self.assertEqual(decision_gate(self.case, self.checks, [], audit, score)[0], "APPROVE")
        low = calculate_score(self.case, BUNDLE, self.checks, [], {"verdict": "INSUFFICIENT"},
                              {"source-0": 0.1, "source-1": 0.1, "source-2": 0.1})
        self.assertEqual(low["score"], 76.0)
        self.assertEqual(decision_gate(self.case, self.checks, [], audit, low)[0], "MANUAL_REVIEW")

    def test_unverified_required_claims_cannot_be_approved(self):
        case = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"))
        checks = evaluate(BUNDLE, case["claims"])
        proposal = {**self.proposal, "evidence_ids": [claim["evidence_id"] for claim in case["claims"]]}
        audit = audit_proposal(case, BUNDLE, proposal, checks, [], [])
        score = calculate_score(case, BUNDLE, checks, [], audit)
        decision, _ = decision_gate(case, checks, [], audit, score)
        self.assertEqual(audit["verdict"], "DISAGREE")
        self.assertEqual(decision, "MANUAL_REVIEW")

    def test_unverified_arabic_issue_date_requires_review_even_if_policy_does_not(self):
        case = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "F38101"),
                         ("date", "2026-03-04"))
        for claim in case["claims"]:
            claim["verification_status"] = "verified"
        case["claims"][-1]["verification_status"] = "unverified"
        case["claims"][-1]["text_span"] = "التاريخ 04/03/2026"
        checks = evaluate(BUNDLE, case["claims"])
        proposal = {"decision": "MANUAL_REVIEW", "evidence_ids": [c["evidence_id"] for c in case["claims"]]}
        audit = audit_proposal(case, BUNDLE, proposal, checks, [], [])
        score = calculate_score(case, BUNDLE, checks, [], audit)
        self.assertEqual(audit["verdict"], "INSUFFICIENT")
        self.assertEqual(decision_gate(case, checks, [], audit, score)[0], "MANUAL_REVIEW")
        case["claims"][-1]["verification_status"] = "verified"
        audit = audit_proposal(case, BUNDLE, {**proposal, "decision": "APPROVE"}, checks, [], [])
        score = calculate_score(case, BUNDLE, checks, [], audit)
        self.assertEqual(decision_gate(case, checks, [], audit, score)[0], "APPROVE")

    def test_gate_precedence(self):
        score = {"score": 100, "approve_threshold": 80}
        reject_case = case_with(("category", "prohibited"))
        reject_checks = evaluate(BUNDLE, reject_case["claims"])
        self.assertEqual(decision_gate(reject_case, reject_checks, [], {"verdict": "DISAGREE"}, score)[0], "REJECT")
        reject_case["documents"] = [{"id": "doc", "extraction_status": "ocr_required"}]
        self.assertEqual(decision_gate(reject_case, reject_checks, [], {"verdict": "AGREE"}, score)[0], "MANUAL_REVIEW")
        reject_case["documents"] = [{"id": "doc", "extraction_status": "unsupported_language"}]
        self.assertEqual(decision_gate(reject_case, reject_checks, [], {"verdict": "AGREE"}, score)[0], "MANUAL_REVIEW")
        self.assertEqual(decision_gate(self.case, self.checks, [], {"verdict": "DISAGREE"}, score)[0], "MANUAL_REVIEW")

    def test_rejected_extracted_claim_requires_manual_review(self):
        rejected = case_with(("amount", 100), ("vendor", "Acme"), ("invoice_id", "INV-1"))
        rejected["claims"][0]["verification_status"] = "verified"
        rejected["claims"][1]["verification_status"] = "verified"
        rejected["claims"][2]["verification_status"] = "rejected"
        checks = evaluate(BUNDLE, rejected["claims"])
        proposal = {"decision": "APPROVE", "evidence_ids": ["source-0", "source-1", "source-2"]}
        audit = audit_proposal(rejected, BUNDLE, proposal, checks, [], [])
        score = calculate_score(rejected, BUNDLE, checks, [], audit)
        decision, _ = decision_gate(rejected, checks, [], audit, score)
        self.assertEqual(audit["verdict"], "DISAGREE")
        self.assertTrue(any("Source evidence supports MANUAL_REVIEW" in finding
                            for finding in audit["findings"]))
        self.assertEqual(decision, "MANUAL_REVIEW")


if __name__ == "__main__":
    unittest.main()
