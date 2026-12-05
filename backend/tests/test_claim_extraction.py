import unittest

from app.main import StructuredEvidence, extract, normalize_replay_value, normalize_structured_facts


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

    def test_header_vendor_bill_number_and_long_form_date_are_extracted(self):
        claims = extract(
            "COMMERCIAL INVOICE\nEvergreen Lab Supplies Corp.\n"
            "8600 Industrial Pkwy, Bristol LS1 3QT, UK\n\n"
            "Bill No.: 2025-62949\nInvoice Date: 28 May 2025\n"
            "Billed To:\nRedstone Logistics LLP\n",
            "evidence-4", "invoice.txt", page=2,
        )
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["vendor"]["value"], "Evergreen Lab Supplies Corp.")
        self.assertEqual(values["invoice_id"]["value"], "2025-62949")
        self.assertEqual(values["date"]["value"], "2025-05-28")
        self.assertEqual(values["vendor"]["page"], 2)
        self.assertEqual(values["vendor"]["evidence_id"], "evidence-4")

    def test_inline_header_vendor_is_not_confused_with_bill_to_party(self):
        claims = extract(
            "Driftwood Print & Media LLC         INVOICE\n"
            "5828 Riverside Dr, Pune, MH 445098, IN\n"
            "Invoice No.: SI-52154\nDate of Issue: 09/01/2025\n"
            "Bill To:\nLakeshore Textiles Inc.\n",
            "evidence-5", "invoice.txt",
        )
        values = {claim["field_name"]: claim["value"] for claim in claims}
        self.assertEqual(values["vendor"], "Driftwood Print & Media LLC")
        self.assertEqual(values["invoice_id"], "SI-52154")
        self.assertNotIn("date", values)  # Ambiguous numeric dates stay unnormalized.
        self.assertNotEqual(values["vendor"], "Lakeshore Textiles Inc.")

    def test_plain_header_vendor_and_invoice_number_without_colon_are_extracted(self):
        claims = extract(
            "Larkfield Stationers\nA fictional company\n"
            "22 Example Market, Sampleton 000 000\n"
            "TAX INVOICE\nInvoice no. INV-2026-0142\n"
            "Invoice date 18 September 2026\nTotal due ₹17,348.36\n"
            "Bill To\nExample Traders (fictional)",
            "evidence-9", "sample-invoice.pdf",
        )
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["vendor"]["value"], "Larkfield Stationers")
        self.assertEqual(values["invoice_id"]["value"], "INV-2026-0142")
        self.assertEqual(values["date"]["value"], "2026-09-18")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]),
                         ("17348.36", "INR"))

    def test_invoice_number_is_not_taken_from_payment_instructions(self):
        claims = extract(
            "Invoice no.\nINV-2026-0142\nPlease quote the invoice number with your payment.",
            "evidence-10", "sample-invoice.pdf",
        )
        invoice_ids = [claim["value"] for claim in claims if claim["field_name"] == "invoice_id"]
        self.assertEqual(invoice_ids, ["INV-2026-0142"])

    def test_amount_with_three_decimal_places_is_not_partially_extracted(self):
        claims = extract("Invoice ID: INV-123\nVendor: Acme\nTotal: INR 1000.999",
                         "evidence-precision", "invoice.txt")
        self.assertFalse(any(claim["field_name"] == "amount" for claim in claims))

    def test_final_invoice_total_and_aud_cad_currency_symbols_are_extracted(self):
        for text, expected, currency in (
            ("Description Qty Unit Price Amount\nWidget 2 10.00 20.00\n"
             "Subtotal A$20.00\nBalance Due A$22.00", "22.00", "AUD"),
            ("Description Qty Amount\nWidget 1 20.00\n"
             "Subtotal CA$20.00\nAmount Due CA$21.50", "21.50", "CAD"),
        ):
            with self.subTest(currency=currency):
                claims = extract(text, "evidence-6", "invoice.txt")
                amounts = [claim for claim in claims if claim["field_name"] == "amount"]
                self.assertEqual([(claim["value"], claim["currency"]) for claim in amounts],
                                 [(expected, currency)])

    def test_amount_column_header_does_not_consume_next_line_quantity(self):
        claims = extract("Description Qty Unit Price Amount\nWidget 2 10.00 20.00\n",
                         "evidence-7", "invoice.txt")
        self.assertFalse(any(claim["field_name"] in {"amount", "payment_amount"}
                             for claim in claims))

    def test_unambiguous_numeric_date_is_normalized(self):
        claims = extract("Invoice Date: 20/05/2025", "evidence-8", "invoice.txt")
        date_claim = next(claim for claim in claims if claim["field_name"] == "date")
        self.assertEqual(date_claim["value"], "2025-05-20")

    def test_invoice_date_on_next_pdf_text_line_is_extracted(self):
        claims = extract("Invoice date\n18 September 2026\nDue date\n18 October 2026",
                         "evidence-date", "invoice.pdf")
        dates = [claim["value"] for claim in claims if claim["field_name"] == "date"]
        self.assertEqual(dates, ["2026-09-18"])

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

    def test_structured_manager_approval_preserves_boolean_values(self):
        facts, _ = normalize_structured_facts(StructuredEvidence(
            facts={"manager_approval": True}))
        self.assertIs(facts["manager_approval"], True)

    def test_replay_rejects_invalid_values_and_normalizes_supported_values(self):
        with self.assertRaisesRegex(ValueError, "number"):
            normalize_replay_value("amount", "not-a-number", "INR")
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            normalize_replay_value("date", "09/01/2025", None)
        self.assertEqual(normalize_replay_value("amount", "1000.00", "INR"), ("1000.00", "INR"))
        self.assertEqual(normalize_replay_value("payment_status", "PAID", None), ("paid", None))


if __name__ == "__main__":
    unittest.main()
