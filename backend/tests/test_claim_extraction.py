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

    def test_ocr_merged_date_columns_are_parsed_without_polluting_vendor(self):
        claims = extract(
            "Nicholson PLC\nFlat 42W, Wright Plain\nVAT No.: IE2680746T\n"
            "Invoice No.: INV-2026-8425 Bill to\n"
            "Invoice date: 18 Jun 2026 Francis LLC\nDue date: 18 Jul 2026",
            "evidence-ocr-date", "en-001.pdf",
        )
        values = {claim["field_name"]: claim["value"] for claim in claims}
        self.assertEqual(values["vendor"], "Nicholson PLC")
        self.assertEqual(values["date"], "2026-06-18")

        claims = extract(
            "Griffiths, Black and Martin\nStudio 5, Cook Stravenue\n"
            "Invoice No.: INV47310\nBill to\n"
            "Invoice date: 2026-05-02 Chapman Inc",
            "evidence-ocr-iso-date", "en-007.pdf",
        )
        values = {claim["field_name"]: claim["value"] for claim in claims}
        self.assertEqual(values["vendor"], "Griffiths, Black and Martin")
        self.assertEqual(values["date"], "2026-05-02")

    def test_french_invoice_labels_and_locale_amount_are_extracted(self):
        claims = extract(
            "FACTURE N° : FA97782 Client\n"
            "Fournisseur: Delannoy\nDate : 13 février 2026 Payet Lenoir SA\n"
            "Total TTC 61 827,77 EUR",
            "evidence-fr", "fr-001.pdf",
        )
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["invoice_id"]["value"], "FA97782")
        self.assertEqual(values["vendor"]["value"], "Delannoy")
        self.assertEqual(values["date"]["value"], "2026-02-13")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]), ("61827.77", "EUR"))

    def test_french_ocr_header_preserves_legal_suffix_and_punctuated_supplier(self):
        for text, expected in (("Parent Roussel S.A.\nFACTURE\nFacture N° FA11206", "Parent Roussel S.A."),
                               (": Colas :\nFACTURE\nFacture N° FA42710", "Colas")):
            with self.subTest(expected=expected):
                claims = extract(text, "evidence-fr-header", "invoice.pdf")
                self.assertEqual(next(c["value"] for c in claims if c["field_name"] == "vendor"), expected)

    def test_arabic_invoice_labels_and_three_decimal_tnd_amount_are_extracted(self):
        claims = extract(
            "البائع: شركة بديرية للخدمات\nرقم الفاتورة: F38101\n"
            "تاريخ الفاتورة: 2026-03-04\nالمجموع: 30 183,844 TND",
            "evidence-ar", "ar-001.pdf",
        )
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["vendor"]["value"], "شركة بديرية للخدمات")
        self.assertEqual(values["invoice_id"]["value"], "F38101")
        self.assertEqual(values["date"]["value"], "2026-03-04")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]), ("30183.844", "TND"))

    def test_arabic_currency_symbols_and_indic_digits_are_normalized_without_guessing_riyal(self):
        for text, expected_value, expected_currency in (
            ("الإجمالي النهائي: ٣٧٬٥٥٧٫٠٠ د.إ", "37557.00", "AED"),
            ("المجموع: ١٠٬١٧١٫٦١ ج.م", "10171.61", "EGP"),
            ("Total: SAR 18065.10", "18065.10", "SAR"),
        ):
            with self.subTest(currency=expected_currency):
                claim = next(claim for claim in extract(text, "evidence-ar-currency", "ar.pdf")
                             if claim["field_name"] == "amount")
                self.assertEqual((claim["value"], claim["currency"]),
                                 (expected_value, expected_currency))

        riyal = next(claim for claim in extract("المجموع: ٦٬٢٤٧٫٠٠ ريال", "evidence-riyal", "ar.pdf")
                     if claim["field_name"] == "amount")
        self.assertEqual((riyal["value"], riyal["currency"]), ("6247.00", None))

    def test_arabic_decimal_and_grouping_separators_parse_without_truncation(self):
        for text, expected_value, expected_currency in (
            ("المجموع: ٣٧٬٥٥٧٫٠٠ د.إ", "37557.00", "AED"),
            ("المجموع: ١٠٬١٧١٫٦١ ج.م", "10171.61", "EGP"),
            ("المجموع: ٣٠٬١٨٣٫٨٤٤ TND", "30183.844", "TND"),
        ):
            with self.subTest(currency=expected_currency):
                claim = next(claim for claim in extract(text, "evidence-ar-separators", "ar.pdf")
                             if claim["field_name"] == "amount")
                self.assertEqual((claim["value"], claim["currency"]),
                                 (expected_value, expected_currency))

    def test_sparse_arabic_ocr_fields_keep_source_spans(self):
        text = ("شركة بديرية للخدمات\nرقم الفاتورة\nF38101\nالتاريخ\n04/03/2026\n"
                "تاريخ الاستحقاق\n18/04/2026\nالمجموع الجملي\n"
                "1.974,644 TND\n30 183,844 TND")
        claims = extract(text, "evidence-ar-ocr", "ar-001.pdf")
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["invoice_id"]["value"], "F38101")
        self.assertEqual(values["date"]["value"], "2026-03-04")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]),
                         ("30183.844", "TND"))
        for field in ("invoice_id", "date", "amount"):
            claim = values[field]
            self.assertIn(text[claim["char_start"]:claim["char_end"]], claim["text_span"])

    def test_arabic_ocr_uses_issue_date_and_total_before_label(self):
        text = ("رقم الفاتورة\nF-2026-4035\n2026/07/06\nالتاريخ\n"
                "تاريخ الاستحقاق\n2026/09/04\n24 967,380 TND\n"
                "1 747,717 TND\n26 715,097 TND\nالمجموع الخملى\nالعملة\nTND")
        claims = extract(text, "evidence-ar-columns", "ar-008.pdf")
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["date"]["value"], "2026-07-06")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]),
                         ("26715.097", "TND"))

    def test_arabic_ocr_does_not_substitute_vat_for_unreadable_total(self):
        claims = extract("5 446,958 TND\nالمجموع الجملي\n34 115,158 0\nالعملة\nTND",
                         "evidence-ar-total", "ar-007.pdf")
        self.assertFalse(any(claim["field_name"] == "amount" for claim in claims))

    def test_french_ocr_total_tic_and_local_date(self):
        claims = extract("FACTURE\nDate : 06/05/2026\nTotal TIC 7 296,89 EUR",
                         "evidence-fr-ocr", "fr.pdf")
        values = {claim["field_name"]: claim for claim in claims}
        self.assertEqual(values["date"]["value"], "2026-05-06")
        self.assertEqual((values["amount"]["value"], values["amount"]["currency"]),
                         ("7296.89", "EUR"))

    def test_ocr_noise_is_not_reported_as_a_supplier(self):
        claims = extract(
            "nno:\n_. ae Saint Édith FACTU RE\nN° TVA: FR37129468689\n"
            "Facture N° : FA97782 Client",
            "evidence-fr-noise", "fr-001.pdf",
        )
        self.assertFalse(any(claim["field_name"] == "vendor" for claim in claims))

        due_date_claims = extract("تاريخ الاستحقاق: 18/04/2026", "evidence-ar-due", "ar-001.pdf")
        self.assertFalse(any(claim["field_name"] == "date" for claim in due_date_claims))

    def test_ocr_split_invoice_heading_is_not_appended_to_vendor(self):
        for text, expected in (
            ("James-Atkinson INVO IC E\n02 Atkins Ville, Leonberg", "James-Atkinson"),
            ("Johnson-Taylor : IN VOICE\nFlat 33u, Alexander Shore", "Johnson-Taylor"),
            ("Lopez SARL F ACTU RE\nN° TVA: FR123", "Lopez SARL"),
        ):
            with self.subTest(text=text):
                claims = extract(text, "evidence-vendor-ocr", "invoice.pdf")
                vendor = next(claim["value"] for claim in claims if claim["field_name"] == "vendor")
                self.assertEqual(vendor, expected)

    def test_vendor_prefers_full_name_after_short_brand_heading(self):
        claims = extract("Apex\nApex Solutions\nVAT No.: 123456\nInvoice # INV-24097",
                         "evidence-vendor-brand", "invoice.pdf")
        vendor = next(claim["value"] for claim in claims if claim["field_name"] == "vendor")
        self.assertEqual(vendor, "Apex Solutions")

    def test_ocr_vendor_suffix_ends_supplier_before_buyer_column(self):
        claims = extract(
            "Seller Customer Inv. Number\n"
            "Vertex Technologies Ine, Pioneer Group Ltd, INV-39493",
            "evidence-vendor-columns", "invoice.pdf",
        )
        vendor = next(claim["value"] for claim in claims if claim["field_name"] == "vendor")
        self.assertEqual(vendor, "Vertex Technologies Ine")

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

    def test_prefers_due_total_and_ignores_subtotal_and_net_amount(self):
        claims = extract(
            "Sub Total 46,212.10 $\nNet Amount 23,735.78 $\n"
            "Grand Total 50,866.94 $\nTotal Due 22,593.71 $",
            "evidence-final-total", "invoice.pdf",
        )
        amounts = [claim["value"] for claim in claims if claim["field_name"] == "amount"]
        self.assertEqual(amounts, ["50866.94", "22593.71"])

    def test_ocr_invoice_number_labels_and_inv_dot_value(self):
        for text, expected in (
            ("Inv. Number: INV-36082", "INV-36082"),
            ("Invoice # INV-83390", "INV-83390"),
            ("Invoice Number: INV.13632", "INV-13632"),
        ):
            with self.subTest(text=text):
                claims = extract(text, "evidence-invoice-id-ocr", "invoice.pdf")
                self.assertEqual([c["value"] for c in claims if c["field_name"] == "invoice_id"],
                                 [expected])

    def test_ocr_date_labels_parse_unambiguous_dates_and_skip_ambiguous_dates(self):
        for text, expected in (
            ("Issue Date: 21/10/2024", "2024-10-21"),
            ("Date 2025-05-08", "2025-05-08"),
            ("Invoice Date: 9/7/2025", None),
        ):
            with self.subTest(text=text):
                claims = extract(text, "evidence-date-ocr", "invoice.pdf")
                dates = [c["value"] for c in claims if c["field_name"] == "date"]
                self.assertEqual(dates, [expected] if expected else [])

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
