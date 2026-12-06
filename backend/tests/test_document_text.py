import unittest
from unittest.mock import MagicMock, patch
from PIL import Image

from app.document_text import extract_pages


class DocumentTextTests(unittest.TestCase):
    def test_scanned_pdf_keeps_english_ocr_when_page_is_latin(self):
        page = MagicMock()
        page.get_text.return_value = ""
        page.get_pixmap.return_value.tobytes.return_value = b"image"
        document = MagicMock()
        document.is_encrypted = False
        document.__len__.return_value = 1
        document.__iter__.return_value = iter([page])
        with (
            patch("app.document_text.fitz.open") as open_pdf,
            patch("app.document_text.Image.open"),
            patch("app.document_text.pytesseract.image_to_string", return_value="Invoice No. INV-1") as ocr,
            patch("app.document_text.pytesseract.image_to_osd", return_value="Script: Latin"),
        ):
            open_pdf.return_value.__enter__.return_value = document
            pages, status = extract_pages(b"%PDF-test", "application/pdf")

        self.assertEqual(pages, [(1, "Invoice No. INV-1")])
        self.assertEqual(status, "complete")
        self.assertEqual(ocr.call_args.kwargs["lang"], "eng")
        self.assertEqual(ocr.call_args.kwargs["config"], "--psm 6")

    def test_scanned_non_english_text_is_blocked_but_osd_guess_does_not_block_latin_text(self):
        for script_info, english_text, expected_language, expected_status in (
            ("Script: Latin", "FACTURE N° FA97782", "French", "unsupported_language"),
            ("Script: Arabic", "English invoice INV-12", "OSD Arabic guess", "complete"),
        ):
            with self.subTest(language=expected_language):
                page = MagicMock()
                page.get_text.return_value = ""
                page.get_pixmap.return_value.tobytes.return_value = b"image"
                document = MagicMock()
                document.is_encrypted = False
                document.__len__.return_value = 1
                document.__iter__.return_value = iter([page])
                with (
                    patch("app.document_text.fitz.open") as open_pdf,
                    patch("app.document_text.Image.open"),
                    patch("app.document_text.pytesseract.image_to_string", return_value=english_text) as ocr,
                    patch("app.document_text.pytesseract.image_to_osd", return_value=script_info),
                ):
                    open_pdf.return_value.__enter__.return_value = document
                    pages, status = extract_pages(b"%PDF-test", "application/pdf")

                self.assertEqual(pages, [(1, "") if expected_status == "unsupported_language"
                                          else (1, english_text)])
                self.assertEqual(status, expected_status)
                ocr.assert_called_once()
                self.assertEqual(ocr.call_args.kwargs["lang"], "eng")

    def test_native_non_english_documents_are_marked_for_review_without_text_claims(self):
        for text in ("فاتورة\nالمورد: شركة النور", "FACTURE\nFournisseur: Delannoy\nMontant: 20 EUR"):
            with self.subTest(text=text):
                pages, status = extract_pages(text.encode("utf-8"), "text/plain")
                self.assertEqual((pages, status), ([(1, "")], "unsupported_language"))

    def test_pdf_stays_in_review_when_any_page_ocr_fails(self):
        first_page = MagicMock()
        first_page.get_text.return_value = "Invoice text"
        second_page = MagicMock()
        second_page.get_text.return_value = ""
        second_page.get_pixmap.return_value.tobytes.return_value = b"image"
        document = MagicMock()
        document.is_encrypted = False
        document.__len__.return_value = 2
        document.__iter__.return_value = iter([first_page, second_page])
        with patch("app.document_text.fitz.open") as open_pdf, \
             patch("app.document_text.Image.open"), \
             patch("app.document_text.pytesseract.image_to_string", side_effect=RuntimeError("OCR failed")):
            open_pdf.return_value.__enter__.return_value = document
            pages, status = extract_pages(b"%PDF-test", "application/pdf")

        self.assertEqual(pages, [(1, "Invoice text"), (2, "")])
        self.assertEqual(status, "ocr_required")


if __name__ == "__main__":
    unittest.main()
