import unittest
from pathlib import Path
from pydantic import ValidationError

from app.policy_config import Condition, load_bundle
from app.policy_engine import evaluate

BUNDLE = load_bundle(Path("policies/demo-expense.json"))


def claim(field, value, evidence="doc"):
    return {"field_name": field, "value": value, "currency": "INR" if field in {"amount", "payment_amount"} else None, "evidence_id": evidence}


class PolicyEngineTests(unittest.TestCase):
    def test_complete_small_claim(self):
        checks = evaluate(BUNDLE, [claim("amount", 100), claim("vendor", "Acme"), claim("invoice_id", "A-1")])
        self.assertEqual([item["status"] for item in checks], ["PASS", "NOT_APPLICABLE", "NOT_APPLICABLE", "NOT_APPLICABLE"])

    def test_missing_or_denied_manager_approval(self):
        base = [claim("amount", 25000), claim("vendor", "Acme"), claim("invoice_id", "A-1")]
        missing = evaluate(BUNDLE, base)[1]
        self.assertEqual((missing["status"], missing["action"], missing["missing_evidence"]), ("PENDING", "MANUAL_REVIEW", ["manager_approval"]))
        denied = evaluate(BUNDLE, base + [claim("manager_approval", False, "manager")])[1]
        self.assertEqual((denied["status"], denied["action"], denied["invalid_evidence"]), ("FAIL", "MANUAL_REVIEW", ["manager_approval"]))
        approved = evaluate(BUNDLE, base + [claim("manager_approval", True, "manager")])[1]
        self.assertEqual(approved["status"], "PASS")

    def test_prohibited_category_rejects_with_evidence(self):
        check = evaluate(BUNDLE, [claim("category", "Prohibited", "category-source")])[2]
        self.assertEqual((check["status"], check["action"], check["evidence_ids"]), ("FAIL", "REJECT", ["category-source"]))

    def test_unpaid_or_pending_reimbursements_require_manual_review(self):
        for status in ("unpaid", "pending"):
            check = evaluate(BUNDLE, [claim("payment_status", status)])[3]
            self.assertEqual((check["status"], check["action"]), ("FAIL", "MANUAL_REVIEW"))
        paid = evaluate(BUNDLE, [claim("payment_status", "paid")])[3]
        self.assertEqual(paid["status"], "NOT_APPLICABLE")

    def test_declarative_operators_and_validation(self):
        fields = {"amount": [claim("amount", 5)]}
        from app.policy_engine import _matches
        for op, value, expected in [("gte", 5, True), ("lt", 6, True), ("lte", 4, False), ("not_equals", 7, True), ("exists", None, True)]:
            self.assertEqual(_matches(Condition(field="amount", operator=op, value=value), fields)[0], expected)
        self.assertTrue(_matches(Condition(operator="all", conditions=[Condition(field="amount", operator="gt", value=4), Condition(field="amount", operator="in", value=[5, 6])]), fields)[0])
        with self.assertRaises(ValidationError):
            Condition(field="amount", operator="python_eval", value="1")
        self.assertEqual(Condition(field="amount", operator="gt", value=20, currency="USD").currency, "USD")
        with self.assertRaises(ValidationError):
            Condition(field="amount", operator="in", value=[20], currency="USD")
        with self.assertRaises(ValidationError):
            Condition(field="amount", operator="gt", value=20, currency="US")


if __name__ == "__main__":
    unittest.main()
