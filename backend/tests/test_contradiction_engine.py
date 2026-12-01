import unittest
from app.contradiction_engine import detect


def claim(field, value, identifier):
    return {"field_name": field, "value": value, "claim_id": identifier, "evidence_id": identifier}


class ContradictionEngineTests(unittest.TestCase):
    def test_invoice_payment_amount_mismatch(self):
        findings = detect([claim("amount", 100, "a"), claim("payment_amount", 90, "b")])
        self.assertEqual([item["type"] for item in findings], ["NUMERIC"])
        self.assertEqual(findings[0]["evidence_ids"], ["a", "b"])

    def test_duplicate_requires_same_vendor(self):
        prior = [{"case_id": "old", "invoice_id": "INV-1", "vendor": "Other Vendor"}]
        current = [claim("invoice_id", "INV-1", "i"), claim("vendor", "Acme", "v")]
        self.assertEqual(detect(current, prior), [])
        prior[0]["vendor"] = "Acme"
        self.assertEqual(detect(current, prior)[0]["type"], "DUPLICATE")

    def test_temporal_and_status_conflicts(self):
        current = [claim("date", "2026-12-01", "d1"), claim("date", "2026-12-02", "d2"), claim("payment_status", "paid", "p1"), claim("payment_status", "unpaid", "p2")]
        self.assertEqual({item["type"] for item in detect(current)}, {"TEMPORAL", "SEMANTIC"})


if __name__ == "__main__":
    unittest.main()
