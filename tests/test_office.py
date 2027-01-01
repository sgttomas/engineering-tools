"""In-memory fixtures only. Each optional reader can be tested separately."""

import importlib.util
import sys
import unittest
from io import BytesIO
from unittest.mock import patch

from englib.model import LibraryError, Passage
from englib.office import extract_office


def serialized(document):
    output = BytesIO()
    document.save(output)
    return output.getvalue()


class OfficeErrorsTest(unittest.TestCase):
    def test_unsupported_format(self):
        with self.assertRaisesRegex(LibraryError, "Unsupported Office") as error:
            extract_office(".private", b"")
        self.assertNotIn("private", str(error.exception))

    def test_missing_dependencies(self):
        for suffix, module, package in (
            (".xlsx", "openpyxl", "openpyxl"),
            (".docx", "docx", "python-docx"),
        ):
            with self.subTest(suffix=suffix), patch.dict(sys.modules, {module: None}):
                with self.assertRaisesRegex(LibraryError, package):
                    extract_office(suffix, b"")


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "openpyxl unavailable")
class ExcelTest(unittest.TestCase):
    def setUp(self):
        from openpyxl import Workbook

        self.book = Workbook()
        self.sheet = self.book.active

    def test_quoted_sheet_sparse_cells_and_stored_formulas(self):
        from openpyxl.worksheet.formula import ArrayFormula

        sheet = self.sheet
        sheet.title = "Pump's ! tests"
        sheet["A1"] = 0
        sheet["A1"].number_format = "0.00%"
        sheet["B1"] = False
        sheet["C1"] = "=1/0"
        sheet["A2"] = ArrayFormula("A2", "=SUM(A1:B1)")
        sheet["AZ120"] = "Last"
        self.assertEqual(
            extract_office(".xlsx", serialized(self.book)),
            [
                Passage("'Pump''s ! tests'!A1", "0"),
                Passage("'Pump''s ! tests'!B1", "False"),
                Passage("'Pump''s ! tests'!C1", "=1/0"),
                Passage("'Pump''s ! tests'!A2", "=SUM(A1:B1)"),
                Passage("'Pump''s ! tests'!AZ120", "Last"),
            ],
        )

    def test_formula_without_an_expression_does_not_become_an_object_address(self):
        from openpyxl.worksheet.formula import DataTableFormula

        self.sheet["A2"] = DataTableFormula("A2", r1="A1")
        with self.assertRaisesRegex(LibraryError, "unsupported"):
            extract_office(".xlsx", serialized(self.book))

    def test_hidden_sheets_rows_and_column_ranges(self):
        for state in ("hidden", "veryHidden"):
            sheet = self.book.create_sheet()
            sheet.sheet_state = state
            sheet["A1"] = "omitted"
        self.sheet.append(["omitted"])
        self.sheet.row_dimensions[1].hidden = True
        self.sheet.append(["shown", "omitted", "omitted", "omitted", "omitted", " "])
        self.sheet.column_dimensions.group("B", "D", hidden=True)
        self.sheet.column_dimensions["E"].hidden = True
        self.assertEqual(
            extract_office(".xlsx", serialized(self.book)),
            [Passage("'Sheet'!A2", "shown")],
        )

    def test_empty_and_malformed(self):
        self.sheet["A1"] = "hidden"
        self.sheet.row_dimensions[1].hidden = True
        with self.assertRaisesRegex(LibraryError, "No visible text"):
            extract_office(".xlsx", serialized(self.book))
        with self.assertRaisesRegex(LibraryError, "Cannot read"):
            extract_office(".xlsx", b"broken")

    def test_parser_details_do_not_reach_errors(self):
        with patch("openpyxl.load_workbook", side_effect=ValueError("private text")):
            with self.assertRaises(LibraryError) as error:
                extract_office(".xlsx", b"")
        self.assertNotIn("private text", str(error.exception))
        self.assertTrue(error.exception.__suppress_context__)


@unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx unavailable")
class WordTest(unittest.TestCase):
    def setUp(self):
        from docx import Document

        self.document = Document()

    def test_body_order_blank_blocks_and_merged_cells(self):
        doc = self.document
        doc.add_paragraph("")
        paragraph = doc.add_paragraph("Test ")
        paragraph.add_run("hidden").font.hidden = True
        paragraph.add_run("method")
        doc.add_table(rows=1, cols=1)
        table = doc.add_table(rows=2, cols=3)
        table.cell(0, 0).merge(table.cell(1, 1)).text = "Pressure"
        table.cell(1, 2).text = "Line 1\nLine 2"
        doc.add_paragraph("After")
        self.assertEqual(
            extract_office(".docx", serialized(doc)),
            [
                Passage("paragraph 2", "Test method"),
                Passage("table 2 row 1 column 1", "Pressure"),
                Passage("table 2 row 2 column 3", "Line 1\nLine 2"),
                Passage("paragraph 3", "After"),
            ],
        )

    def test_empty_and_malformed(self):
        self.document.add_paragraph("   ")
        with self.assertRaisesRegex(LibraryError, "No visible text"):
            extract_office(".docx", serialized(self.document))
        with self.assertRaisesRegex(LibraryError, "Cannot read"):
            extract_office(".docx", b"broken")
