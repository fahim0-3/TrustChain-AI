import json
import tempfile
import unittest
from pathlib import Path

import fitz

from evaluations.ocr_candidates import score


class OcrCandidateTests(unittest.TestCase):
    def test_scores_manifest_with_expected_claims(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text(
                    (72, 72),
                    "Vendor: Example Supplier\nInvoice ID: INV-123\nDate: 2026-12-06\nTotal: INR 1250.00",
                )
                (root / "invoice.pdf").write_bytes(pdf.tobytes())
            manifest = root / "manifest.jsonl"
            manifest.write_text(json.dumps({
                "file": "invoice.pdf",
                "expected_claims": [
                    {"field_name": "vendor", "value": "Example Supplier"},
                    {"field_name": "invoice_id", "value": "INV-123"},
                    {"field_name": "date", "value": "2026-12-06"},
                    {"field_name": "amount", "value": "1250.00", "currency": "INR"},
                ],
            }) + "\n", encoding="utf-8")

            result = score(root, "production", manifest=manifest)

            self.assertEqual(result["files"], 1)
            self.assertEqual((result["tp"], result["fp"], result["fn"], result["exact"]), (4, 0, 0, 1))


if __name__ == "__main__":
    unittest.main()
