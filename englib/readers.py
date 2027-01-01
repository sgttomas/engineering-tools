"""Extract located text from a single in-memory source revision."""

import csv
import logging
import warnings
from io import BytesIO, StringIO
from threading import Lock

from .model import LibraryError, Passage


def _column(number: int) -> str:
    """Convert a one-based column number to A, B, ..., Z, AA, ..."""
    label = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        label = chr(ord("A") + remainder) + label
    return label


def _read_text(suffix: str, data: bytes) -> list[Passage]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LibraryError("Expected UTF-8 text") from None
    if "\x00" in text:
        raise LibraryError("Unexpected null byte in text")

    # Keep the original newline sequences inside quoted fields.
    stream = StringIO(text, newline="")
    if suffix in {".csv", ".tsv"}:
        delimiter = "," if suffix == ".csv" else "\t"
        rows = csv.reader(stream, delimiter=delimiter, strict=True)
        try:
            return [
                Passage(f"cell:{_column(column)}{number}", value)
                for number, row in enumerate(rows, 1)
                for column, value in enumerate(row, 1)
                if value.strip()
            ]
        except csv.Error:
            raise LibraryError("Cannot read delimited text") from None
    return [
        Passage(f"line:{number}", line.rstrip("\r\n"))
        for number, line in enumerate(stream, 1)
        if line.strip()
    ]


class _PdfDiagnostics(logging.Handler):
    """Only remember whether the parser reported a problem, never its content."""

    failed = False

    def emit(self, record: logging.LogRecord) -> None:
        self.failed = True


_pdf_lock = Lock()


def _read_pdf(data: bytes) -> list[Passage]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise LibraryError("Reading PDFs requires pypdf") from None

    # A parser can log an unsupported encoding, then still return guessed
    # text. Capture diagnostics at the package logger before they reach stderr.
    with _pdf_lock, warnings.catch_warnings():
        log = logging.getLogger("pypdf")
        prior = log.handlers, log.propagate, log.level
        diagnostics = _PdfDiagnostics(logging.WARNING)
        try:
            log.handlers, log.propagate = [diagnostics], False
            log.setLevel(logging.WARNING)
            warnings.simplefilter("error", UserWarning)
            reader = PdfReader(BytesIO(data), strict=True)
            passages = [
                Passage(f"page:{number}", text)
                for number, page in enumerate(reader.pages, 1)
                if (text := page.extract_text()).strip()
            ]
        except Exception:
            # Parser errors can contain excerpts of the original file.
            raise LibraryError("Cannot read PDF text layer") from None
        finally:
            log.handlers, log.propagate, level = prior
            log.setLevel(level)
            diagnostics.close()
        if diagnostics.failed:
            raise LibraryError("PDF reader reported a problem with the text layer")
        return passages


def extract(suffix: str, data: bytes) -> list[Passage]:
    """Read nonblank passages, preserving their one-based source locations."""
    suffix = suffix.lower()
    if suffix in {".txt", ".md", ".markdown", ".csv", ".tsv"}:
        passages = _read_text(suffix, data)
    elif suffix == ".pdf":
        passages = _read_pdf(data)
    elif suffix in {".docx", ".xlsx"}:
        from .office import extract_office

        passages = extract_office(suffix, data)
    else:
        raise LibraryError("Unsupported file format")
    if not passages:
        raise LibraryError("No readable text found")
    return passages
