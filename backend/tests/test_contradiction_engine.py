import unittest
from app.contradiction_engine import detect


def claim(field, value, identifier, currency=None):
    return {"field_name": field, "value": value, "claim_id": identifier, "evidence_id": identifier, "currency": currency}


class ContradictionEngineTests(unittest.TestCase):
    def test_invoice_payment_amount_mismatch(self):
        findings = detect([claim("amount", 100, "a", "INR"), claim("payment_amount", 90, "b", "INR")])
        self.assertEqual([item["type"] for item in findings], ["NUMERIC"])
        self.assertEqual(findings[0]["evidence_ids"], ["a", "b"])

    def test_amounts_in_different_currencies_are_not_compared_numerically(self):
        findings = detect([claim("amount", "100.00", "invoice", "INR"),
                           claim("payment_amount", "100.00", "payment", "USD")])
        self.assertEqual([item["type"] for item in findings], ["CURRENCY"])
        self.assertEqual(findings[0]["currencies"], ["INR", "USD"])
        self.assertEqual(findings[0]["evidence_ids"], ["invoice", "payment"])

    def test_currency_aliases_normalize_before_numeric_comparison(self):
        findings = detect([claim("amount", "100.00", "invoice", "₹"),
                           claim("payment_amount", "90.00", "payment", "INR")])
        self.assertEqual([item["type"] for item in findings], ["NUMERIC"])

    def test_duplicate_requires_same_vendor(self):
        prior = [{"case_id": "old", "invoice_id": "INV-1", "vendor": "Other Vendor"}]
        current = [claim("invoice_id", "INV-1", "i"), claim("vendor", "Acme", "v")]
        self.assertEqual(detect(current, prior), [])
        prior[0]["vendor"] = "Acme"
        self.assertEqual(detect(current, prior)[0]["type"], "DUPLICATE")

    def test_temporal_and_status_conflicts(self):
        current = [claim("date", "2026-12-01", "d1"), claim("date", "2026-12-02", "d2"), claim("payment_status", "paid", "p1"), claim("payment_status", "unpaid", "p2")]
        self.assertEqual({item["type"] for item in detect(current)}, {"TEMPORAL", "SEMANTIC"})

    def test_conflicting_manager_approvals_are_high_severity(self):
        findings = detect([claim("manager_approval", True, "approved"),
                           claim("manager_approval", False, "denied")])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["field"], "manager_approval")
        self.assertEqual(findings[0]["severity"], "high")


if __name__ == "__main__":
    unittest.main()
