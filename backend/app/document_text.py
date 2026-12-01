"""Bounded extraction of text with page-level provenance."""
import fitz

MAX_PAGES = 50
MAX_TEXT_CHARS = 1_000_000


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
                    total += len(text)
                    if total > MAX_TEXT_CHARS:
                        raise DocumentParsingError("PDF text exceeds the extraction limit")
                    pages.append((number, text))
        except (fitz.FileDataError, fitz.EmptyFileError) as error:
            raise DocumentParsingError("PDF could not be parsed") from error
        status = "complete" if any(text.strip() for _, text in pages) else "ocr_required"
        return pages, status
    if mime_type in {"text/plain", "text/csv", "application/json"}:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DocumentParsingError("Text document must use UTF-8") from error
        if len(text) > MAX_TEXT_CHARS:
            raise DocumentParsingError("Text exceeds the extraction limit")
        return [(1, text)], "complete" if text.strip() else "empty"
    return [], "ocr_required"
