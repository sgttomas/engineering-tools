"""Extract located text from a single in-memory source revision."""

import csv
from io import BytesIO, StringIO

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


def _read_pdf(data: bytes) -> list[Passage]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise LibraryError("Reading PDFs requires pypdf") from None

    try:
        reader = PdfReader(BytesIO(data), strict=True)
        return [
            Passage(f"page:{number}", text)
            for number, page in enumerate(reader.pages, 1)
            if (text := page.extract_text()).strip()
        ]
    except Exception:
        # Parser exceptions vary by PDF object and can include source bytes.
        raise LibraryError("Cannot read PDF text layer") from None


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
