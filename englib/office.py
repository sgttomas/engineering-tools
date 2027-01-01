"""Optional, in-memory readers for trusted Office documents.

Excel passages are stored values as read by openpyxl, without display formats.
Formulas are text, never calculated or replaced with cached results. Shared
formulas may be expanded by the reader. Data tables without a formula
expression are unsupported. Only visible worksheets are included,
excluding hidden rows and columns. Visibility is not an access control.

Word locations count top-level body paragraphs and tables independently,
including empty ones. Each table cell is located at its first grid position.
Headers, footnotes, nested tables and drawings are outside this reader.
Neither reader renders the document or determines visibility from styles.
"""

import warnings
from io import BytesIO

from .model import LibraryError, Passage


def extract_office(suffix: str, data: bytes) -> list[Passage]:
    """Return located text or a source-independent error safe to report."""
    suffix = suffix.lower()
    if suffix not in (".xlsx", ".docx"):
        raise LibraryError("Unsupported Office format. Use .xlsx or .docx.")
    try:
        # Parser warnings can contain source names, formulas or cell values.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            passages = _excel(data) if suffix == ".xlsx" else _word(data)
    except ImportError:
        package = "openpyxl" if suffix == ".xlsx" else "python-docx"
        raise LibraryError(f"Reading {suffix} requires {package}.") from None
    except Exception:
        # Parser failures include arbitrary document text in their messages.
        raise LibraryError(f"Cannot read malformed or unsupported {suffix}.") from None
    if not passages:
        raise LibraryError(f"No visible text found in {suffix} file.")
    return passages


def _excel(data: bytes) -> list[Passage]:
    from openpyxl import load_workbook
    from openpyxl.utils import quote_sheetname
    from openpyxl.worksheet.formula import ArrayFormula

    passages = []
    book = load_workbook(BytesIO(data), data_only=False, keep_links=False)
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            hidden_columns = {
                col
                for span in sheet.column_dimensions.values()
                if span.hidden
                for col in range(span.min, span.max + 1)
            }
            name = quote_sheetname(sheet.title)
            # iter_rows() creates every intervening cell in sparse worksheets.
            for (row, col), cell in sorted(sheet._cells.items()):
                if cell.value is None or col in hidden_columns:
                    continue
                dimension = sheet.row_dimensions.get(row)
                hidden_row = (
                    sheet.sheet_format.zeroHeight
                    if dimension is None
                    else dimension.hidden or dimension.height == 0
                )
                if hidden_row:
                    continue
                value = cell.value
                if cell.data_type == "f":
                    if isinstance(value, ArrayFormula):
                        value = value.text
                    if not isinstance(value, str):
                        # A data table formula has no stored expression.
                        raise ValueError("Unsupported formula")
                text = str(value)
                if text.strip():
                    passages.append(Passage(f"{name}!{cell.coordinate}", text))
    finally:
        book.close()
    return passages


def _word(data: bytes) -> list[Passage]:
    from docx import Document
    from docx.text.hyperlink import Hyperlink
    from docx.text.paragraph import Paragraph

    def paragraph_text(paragraph: Paragraph) -> str:
        return "".join(
            run.text
            for part in paragraph.iter_inner_content()
            for run in (part.runs if isinstance(part, Hyperlink) else [part])
            if not run.font.hidden
        )

    passages = []
    paragraph_number = table_number = 0
    for block in Document(BytesIO(data)).iter_inner_content():
        if isinstance(block, Paragraph):
            paragraph_number += 1
            text = paragraph_text(block)
            if text.strip():
                passages.append(Passage(f"paragraph {paragraph_number}", text))
            continue

        table_number += 1
        seen = set()
        for row_number, row in enumerate(block.rows, 1):
            for column, cell in enumerate(row.cells, row.grid_cols_before + 1):
                # Merged cells occupy several grid positions with the same XML.
                if cell._tc in seen:
                    continue
                seen.add(cell._tc)
                text = "\n".join(paragraph_text(p) for p in cell.paragraphs)
                if text.strip():
                    location = f"table {table_number} row {row_number} column {column}"
                    passages.append(Passage(location, text))
    return passages
