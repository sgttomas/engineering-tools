"""Reader checks with invented, in-memory inputs."""

import unittest
from importlib.util import find_spec
from io import BytesIO
from unittest.mock import patch

from englib.model import LibraryError, Passage
from englib.readers import extract


class TextReaderTests(unittest.TestCase):
    def test_physical_line_numbers_and_spacing(self):
        data = "\ufeff# Café\r\n \t\r  sample  \n\nlast".encode()
        for suffix in (".TXT", ".Md", ".markdown"):
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    extract(suffix, data),
                    [
                        Passage("line:1", "# Café"),
                        Passage("line:3", "  sample  "),
                        Passage("line:5", "last"),
                    ],
                )

    def test_csv_preserves_values_and_counts_logical_rows(self):
        data = '\ufeffcount,,description\r\n\r\n001, ,"a, ""b""\r\nc"\r\n, end '.encode()
        self.assertEqual(
            extract(".CSV", data),
            [
                Passage("cell:A1", "count"),
                Passage("cell:C1", "description"),
                Passage("cell:A3", "001"),
                Passage("cell:C3", 'a, "b"\r\nc'),
                Passage("cell:B4", " end "),
            ],
        )

    def test_tsv_columns_beyond_z_and_quoted_tabs(self):
        data = b"\t" * 25 + b'z\t"one\ttwo"\t1,000'
        self.assertEqual(
            extract(".tsv", data),
            [
                Passage("cell:Z1", "z"),
                Passage("cell:AA1", "one\ttwo"),
                Passage("cell:AB1", "1,000"),
            ],
        )

    def test_no_readable_text(self):
        for suffix, data in ((".md", b""), (".txt", b"\n  \r"), (".csv", b', ,""')):
            with self.subTest(suffix=suffix):
                with self.assertRaisesRegex(LibraryError, "No readable"):
                    extract(suffix, data)

    def test_invalid_input_fails_without_echoing_content(self):
        for suffix, data in (
            (".private", b"private"),
            (".txt", b"private\x00"),
            (".md", b"private\xff"),
            (".csv", b'first,row\n"private'),
            (".tsv", b'"private"unexpected'),
        ):
            with self.subTest(suffix=suffix):
                with self.assertRaises(LibraryError) as caught:
                    extract(suffix, data)
                self.assertNotIn("private", str(caught.exception))


class PdfReaderTests(unittest.TestCase):
    def test_optional_dependency(self):
        with patch.dict("sys.modules", {"pypdf": None}):
            self.assertEqual(extract(".txt", b"text"), [Passage("line:1", "text")])
            with self.assertRaisesRegex(LibraryError, "pypdf"):
                extract(".pdf", b"")

    def _pdf(self, *, encoding=None):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        writer = PdfWriter()
        for label in (b"One", b"", b"Three"):
            page = writer.add_blank_page(width=200, height=100)
            if not label:
                continue
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            if encoding:
                font[NameObject("/Encoding")] = NameObject(encoding)
            fonts = DictionaryObject({NameObject("/F1"): font})
            page["/Resources"][NameObject("/Font")] = fonts
            content = DecodedStreamObject()
            content.set_data(b"BT /F1 12 Tf 10 20 Td (" + label + b") Tj ET")
            page[NameObject("/Contents")] = content
        data = BytesIO()
        writer.write(data)
        return data.getvalue()

    @unittest.skipUnless(find_spec("pypdf"), "requires pypdf")
    def test_unsupported_encoding_cannot_leak_or_pass(self):
        pdf = self._pdf(encoding="/InventedPrivateEncoding")
        with self.assertNoLogs(level="WARNING"), self.assertRaises(LibraryError) as caught:
            extract(".pdf", pdf)
        self.assertNotIn("InventedPrivateEncoding", str(caught.exception))
        self.assertEqual(extract(".pdf", self._pdf())[0].text, "One")

    @unittest.skipUnless(find_spec("pypdf"), "requires pypdf")
    def test_pdf_text_layer(self):
        self.assertEqual(
            extract(".PDF", self._pdf()),
            [
                Passage("page:1", "One"),
                Passage("page:3", "Three"),
            ],
        )

    @unittest.skipUnless(find_spec("pypdf"), "requires pypdf")
    def test_blank_and_malformed_pdf(self):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=100)
        data = BytesIO()
        writer.write(data)
        with self.assertRaisesRegex(LibraryError, "No readable"):
            extract(".pdf", data.getvalue())
        with self.assertRaises(LibraryError) as caught:
            extract(".pdf", b"private")
        self.assertNotIn("private", str(caught.exception))
