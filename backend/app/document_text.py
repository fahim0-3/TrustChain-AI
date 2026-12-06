"""Bounded extraction of text with page-level provenance."""
import fitz
import io
import re
from PIL import Image, UnidentifiedImageError
import pytesseract

MAX_PAGES = 50
MAX_TEXT_CHARS = 1_000_000
Image.MAX_IMAGE_PIXELS = 20_000_000
FRENCH_OCR_MARKERS = re.compile(
    r"\b(?:facture|désignation|echeance|échéance|tva|montant|devise|total ttc)\b",
    re.I,
)
ARABIC_SCRIPT = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]")


class UnsupportedDocumentLanguage(ValueError):
    pass


def _unsupported_language(text: str) -> bool:
    return bool(ARABIC_SCRIPT.search(text) or FRENCH_OCR_MARKERS.search(text))


def _ocr_image(image: Image.Image) -> str:
    # On the current English development set, contrast adjustment/upscaling
    # reduced extraction F1; retain the rendered image and use block-text mode.
    english_text = pytesseract.image_to_string(image, lang="eng", config="--psm 6", timeout=20)
    if ARABIC_SCRIPT.search(english_text) or _unsupported_language(english_text):
        raise UnsupportedDocumentLanguage("Only English invoice documents are currently supported")
    return english_text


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
                unsupported_language = False
                for number, page in enumerate(document, 1):
                    text = page.get_text("text")
                    if text.strip() and _unsupported_language(text):
                        unsupported_language = True
                        text = ""
                    elif not text.strip():
                        try:
                            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                            image = Image.open(io.BytesIO(pixmap.tobytes("png")))
                            text = _ocr_image(image)
                        except UnsupportedDocumentLanguage:
                            unsupported_language = True
                            text = ""
                        except (OSError, RuntimeError, pytesseract.TesseractError, ValueError):
                            text = ""
                    total += len(text)
                    if total > MAX_TEXT_CHARS:
                        raise DocumentParsingError("PDF text exceeds the extraction limit")
                    pages.append((number, text))
        except (fitz.FileDataError, fitz.EmptyFileError) as error:
            raise DocumentParsingError("PDF could not be parsed") from error
        # A readable page does not make the whole PDF complete when another page failed OCR.
        status = ("unsupported_language" if unsupported_language else
                  "complete" if pages and all(text.strip() for _, text in pages) else "ocr_required")
        return pages, status
    if mime_type in {"text/plain", "text/csv", "application/json"}:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DocumentParsingError("Text document must use UTF-8") from error
        if len(text) > MAX_TEXT_CHARS:
            raise DocumentParsingError("Text exceeds the extraction limit")
        if _unsupported_language(text):
            return [(1, "")], "unsupported_language"
        return [(1, text)], "complete" if text.strip() else "empty"
    if mime_type in {"image/png", "image/jpeg"}:
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > 20_000_000:
                    raise DocumentParsingError("Image exceeds pixel limit")
                text = _ocr_image(image.convert("RGB"))
        except UnsupportedDocumentLanguage:
            return [(1, "")], "unsupported_language"
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise DocumentParsingError("Image could not be parsed") from error
        except (RuntimeError, pytesseract.TesseractError):
            text = ""
        return [(1, text)], "complete" if text.strip() else "ocr_required"
    return [], "ocr_required"
