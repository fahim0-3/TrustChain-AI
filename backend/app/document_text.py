"""Bounded extraction of text with page-level provenance."""
import fitz
import io
from PIL import Image, UnidentifiedImageError
import pytesseract

MAX_PAGES = 50
MAX_TEXT_CHARS = 1_000_000
Image.MAX_IMAGE_PIXELS = 20_000_000


class DocumentParsingError(ValueError):
    pass


def extract_pages(data: bytes, mime_type: str) -> tuple[list[tuple[int, str]], str]:
    if mime_type == "application/pdf":
        try:
            with fitz.open(stream=data, filetype="pdf") as document:
                if document.is_encrypted:
                    raise DocumentParsingError("Encrypted PDFs cannot be read")
                if len(document) > MAX_PAGES:
                    raise DocumentParsingError("PDF exceeds the 50-page limit")
                pages = []
                total = 0
                for number, page in enumerate(document, 1):
                    text = page.get_text("text")
                    if not text.strip():
                        try:
                            pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                            image = Image.open(io.BytesIO(pixmap.tobytes("png")))
                            text = pytesseract.image_to_string(image, timeout=15)
                        except (RuntimeError, pytesseract.TesseractError, ValueError):
                            text = ""
                    total += len(text)
                    if total > MAX_TEXT_CHARS:
                        raise DocumentParsingError("PDF text exceeds the extraction limit")
                    pages.append((number, text))
        except (fitz.FileDataError, fitz.EmptyFileError) as error:
            raise DocumentParsingError("PDF could not be parsed") from error
        # A readable page does not make the whole PDF complete when another page failed OCR.
        status = "complete" if pages and all(text.strip() for _, text in pages) else "ocr_required"
        return pages, status
    if mime_type in {"text/plain", "text/csv", "application/json"}:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DocumentParsingError("Text document must use UTF-8") from error
        if len(text) > MAX_TEXT_CHARS:
            raise DocumentParsingError("Text exceeds the extraction limit")
        return [(1, text)], "complete" if text.strip() else "empty"
    if mime_type in {"image/png", "image/jpeg"}:
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > 20_000_000:
                    raise DocumentParsingError("Image exceeds pixel limit")
                text = pytesseract.image_to_string(image.convert("RGB"), timeout=15)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise DocumentParsingError("Image could not be parsed") from error
        except (RuntimeError, pytesseract.TesseractError):
            text = ""
        return [(1, text)], "complete" if text.strip() else "ocr_required"
    return [], "ocr_required"
