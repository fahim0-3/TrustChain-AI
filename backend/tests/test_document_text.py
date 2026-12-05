import unittest
from unittest.mock import MagicMock, patch

from app.document_text import extract_pages


class DocumentTextTests(unittest.TestCase):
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
