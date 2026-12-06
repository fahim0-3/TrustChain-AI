import json
import tempfile
import unittest
from pathlib import Path

import fitz

from evaluations.document_files import score_files


class DocumentFileEvaluationTests(unittest.TestCase):
    def test_scores_pdf_bytes_and_reports_missing_labeled_fact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text((72, 72), "Vendor: Example Supplier\nInvoice ID: INV-123\nTotal: INR 1250.00")
                (root / "invoice.pdf").write_bytes(pdf.tobytes())
            manifest = root / "labels.jsonl"
            manifest.write_text("\ufeff" + json.dumps({"file": "invoice.pdf", "expected_claims": [
                {"field_name": "vendor", "value": "Example Supplier"},
                {"field_name": "invoice_id", "value": "INV-123"},
                {"field_name": "amount", "value": "1250.00", "currency": "INR"},
                {"field_name": "date", "value": "2026-12-06"},
            ]}), encoding="utf-8")
            result = score_files(manifest)
            self.assertEqual((result["true_positive"], result["false_negative"]), (3, 1))
            self.assertEqual(result["cases"][0]["missing"], [["date", "2026-12-06", None]])


if __name__ == "__main__":
    unittest.main()
