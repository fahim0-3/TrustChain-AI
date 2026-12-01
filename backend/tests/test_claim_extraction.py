import unittest

from app.main import StructuredEvidence, extract, normalize_structured_facts


class ClaimExtractionTests(unittest.TestCase):
    def test_invoice_and_payment_amounts_are_separate_exact_decimal_claims(self):
        claims = extract(
            "Invoice amount: INR 1,234.50\nPayment amount: INR 1,234.50",
            "evidence-1",
            "invoice.txt",
        )
        amounts = {claim["field_name"]: claim for claim in claims
                   if claim["field_name"] in {"amount", "payment_amount"}}
        self.assertEqual(set(amounts), {"amount", "payment_amount"})
        self.assertEqual(amounts["amount"]["value"], "1234.50")
        self.assertEqual(amounts["payment_amount"]["value"], "1234.50")
        self.assertEqual(amounts["amount"]["currency"], "INR")
        self.assertEqual(amounts["payment_amount"]["currency"], "INR")

    def test_payment_label_and_currency_alias_are_normalized(self):
        claims = extract("Paid: ₹ 0.10", "evidence-2", "payment.txt")
        payment = next(claim for claim in claims if claim["field_name"] == "payment_amount")
        self.assertEqual(payment["value"], "0.10")
        self.assertEqual(payment["currency"], "INR")

    def test_trailing_currency_is_preserved_and_conflicting_markers_are_unknown(self):
        claims = extract("Total: 10.25 USD\nAmount: USD 10.25 INR", "evidence-3", "invoice.txt")
        amounts = [claim for claim in claims if claim["field_name"] == "amount"]
        self.assertEqual(amounts[0]["currency"], "USD")
        self.assertIsNone(amounts[1]["currency"])

    def test_structured_evidence_preserves_exact_amount_and_currency(self):
        facts, currencies = normalize_structured_facts(StructuredEvidence(
            facts={"payment_amount": "1,234.50", "vendor": "Acme"}, currency="INR"))
        self.assertEqual(facts["payment_amount"], "1234.50")
        self.assertEqual(currencies["payment_amount"], "INR")
        self.assertIsNone(currencies["vendor"])

    def test_structured_evidence_rejects_unknown_fields_and_currency_conflicts(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            normalize_structured_facts(StructuredEvidence(facts={"decision": "APPROVE"}))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            normalize_structured_facts(StructuredEvidence(
                facts={"amount": "USD 10.25"}, currency="INR"))


if __name__ == "__main__":
    unittest.main()
