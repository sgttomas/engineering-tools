"""Single-page OCR with invented fixtures and optional local executables."""

import shutil
import subprocess
import unittest
from hashlib import sha256
from json import dumps
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib import ocr
from englib.model import LibraryError
from tests.test_workflow import invoke

# Header-only raster stubs for the mocked transport.
_PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x64\0\0\0\x32"
_JPEG = b"\xff\xd8\xff\xe0\x00\x04xx\xff\xc0\x00\x08\x08\x00\x32\x00\x64\x01"
_PAGE = (
    b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
    b"left\ttop\twidth\theight\tconf\ttext\n"
    b"1\t1\t0\t0\t0\t0\t0\t0\t100\t50\t-1\t\n"
)
_ROW = b"5\t1\t1\t1\t1\t1\t50\t10\t20\t9\t95.50\tLABEL\n"


def _pdf():
    """A blank first page and a drawn label on the second. No PDF package required."""
    stream = b"BT /F1 32 Tf 40 80 Td (INDIGO LABEL 123) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [3 0 R 4 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 460 160] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 460 160] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    data = b"%PDF-1.4\n"
    xref = b"xref\n0 7\n0000000000 65535 f \n"
    for n, obj in enumerate(objects, 1):
        xref += b"%010d 00000 n \n" % len(data)
        data += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    return data + xref + b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(data)


class OcrTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "inventory.json"

    def _source(self, data=_PNG, suffix=".png", *, use="search", pinned=True):
        name = "private" + suffix
        source = {"id": "scan", "family": "manual", "revision": "B", "path": name, "uses": [use]}
        (self.root / name).write_bytes(data)
        if pinned:
            source["sha256"] = sha256(data).hexdigest()
        self.path.write_text(dumps({"version": 1, "sources": [source]}))

    def test_line_identity_reading_order_flags_and_original_page(self):
        self._source(b"fake", ".PDF")
        tsv = (
            _PAGE
            + _ROW
            + b'5\t1\t1\t1\t1\t2\t80\t10\t17\t9\t79.99\t"3"\n'
            + b"5\t1\t2\t1\t1\t1\t1\t10\t23\t9\t80\tBLUE\n"
        )
        with patch.object(ocr, "_invoke", side_effect=[(_PNG, True), (tsv, True)]) as mock:
            result = ocr.recognize(self.path, "scan", 7)
        renderer, engine = mock.call_args_list
        self.assertEqual(renderer.args[1][:4], ["-f", "7", "-l", "7"])
        self.assertEqual(renderer.args[2], b"fake")
        self.assertEqual(engine.args[2], _PNG)
        self.assertEqual(
            result["citation"],
            {
                "source": "scan",
                "revision": "B",
                "sha256": sha256(b"fake").hexdigest(),
                "location": "page:7",
            },
        )
        self.assertEqual(result["text"], 'LABEL "3"\nBLUE')
        self.assertEqual([w["line"] for w in result["words"]], [1, 1, 2])
        self.assertEqual([w["order"] for w in result["words"]], [1, 2, 3])
        self.assertEqual(result["words"][0]["confidence"], 95.5)
        self.assertEqual(result["words"][1]["flags"], ["low_confidence", "number_or_symbol"])
        self.assertEqual(result["words"][2]["flags"], [])
        self.assertEqual(
            result["flags"],
            ["low_confidence", "number_or_symbol", "ocr_warning", "renderer_warning"],
        )

    def test_blank_image_with_fixed_arguments(self):
        for suffix, data in ((".PNG", _PNG), (".jpg", _JPEG)):
            self._source(data, suffix)
            with (
                patch("englib.ocr.shutil.which", side_effect=lambda name: name),
                patch("englib.ocr.subprocess.run") as run,
            ):
                run.return_value = subprocess.CompletedProcess([], 0, _PAGE, b"")
                result = ocr.recognize(self.path, "scan", 1)
            run.assert_called_once()
            args, kwargs = run.call_args
            self.assertNotIn("private", str(args))
            self.assertNotIn("scan", str(args))
            self.assertFalse(kwargs.get("shell"))
            self.assertEqual(kwargs["input"], data)
            self.assertEqual(kwargs["env"]["OMP_THREAD_LIMIT"], "1")
            self.assertLessEqual(kwargs["timeout"], 30)
            self.assertEqual((result["width"], result["height"]), (100, 50))
            self.assertEqual(
                (result["words"], result["text"], result["flags"]), ([], "", ["no_words"])
            )

    def test_permission_and_page_checks_precede_read(self):
        self._source(use="training")
        with patch.object(ocr.inventory, "read_pinned", side_effect=AssertionError):
            for key in ("scan", "missing"):
                with self.assertRaises(LibraryError):
                    ocr.recognize(self.path, key, 1)
            self._source()
            for page in (True, 1.0, "1", 0, -1, 2, 1_000_000):
                with self.subTest(page=page), self.assertRaises(LibraryError):
                    ocr.recognize(self.path, "scan", page)
            for options in (["--page", "private"], ["--page", 1, "--page", 2]):
                self.assertNotIn("private", invoke("ocr", self.path, "scan", *options, fails=True))

    def test_pins_and_input_limits_precede_external_commands(self):
        with patch.object(ocr, "_invoke", side_effect=AssertionError):
            self._source(pinned=False)
            with self.assertRaisesRegex(LibraryError, "Pin"):
                ocr.recognize(self.path, "scan", 1)
            self._source()
            (self.root / "private.png").write_bytes(b"changed")
            with self.assertRaisesRegex(LibraryError, "changed"):
                ocr.recognize(self.path, "scan", 1)
            self._source()
            with patch.object(ocr, "_MAX_BYTES", 8), self.assertRaises(LibraryError):
                ocr.recognize(self.path, "scan", 1)
            for data in (b"path/to/file\n", _PNG[:16] + b"\0\0\x20\0" * 2):
                self._source(data)
                with self.assertRaises(LibraryError):
                    ocr.recognize(self.path, "scan", 1)

    def test_invalid_word_data_never_becomes_evidence(self):
        for row in (
            b"private",
            _ROW.replace(b"95.50", b"nan"),
            _ROW.replace(b"95.50", b"101"),
            _ROW.replace(b"50\t10", b"99\t10"),
            _ROW.replace(b"5\t1", b"5\t2"),
            _ROW.replace(b"LABEL", b"private\xff"),
            _PAGE,
        ):
            with self.subTest(row=row), self.assertRaises(LibraryError) as error:
                ocr._read_tsv(_PAGE + row, 100, 50)
            self.assertNotIn("private", str(error.exception))

    def test_external_failures_do_not_leak(self):
        self._source()
        with patch("englib.ocr.shutil.which", return_value=None):
            self.assertIn("tesseract", invoke("ocr", self.path, "scan", "--page", 1, fails=True))
        for exc in (
            subprocess.TimeoutExpired("private", 30, stderr=b"private"),
            subprocess.CalledProcessError(2, "private", stderr=b"private"),
            OSError("private"),
        ):
            with (
                patch("englib.ocr.shutil.which", return_value="private"),
                patch("englib.ocr.subprocess.run", side_effect=exc),
            ):
                error = invoke("ocr", self.path, "scan", "--page", 1, fails=True)
                self.assertNotIn("private", error)
                self.assertNotIn(str(self.root), error)

    @unittest.skipUnless(shutil.which("pdftoppm") and shutil.which("tesseract"), "local OCR tools")
    def test_local_cli_uses_only_the_selected_pdf_page(self):
        languages, _ = ocr._invoke("tesseract", ["--list-langs"], b"")
        if b"eng" not in languages.splitlines():
            self.skipTest("English Tesseract data unavailable")
        self._source(_pdf(), ".pdf")
        result = invoke("ocr", self.path, "scan", "--page", 2)
        self.assertEqual(result["citation"]["location"], "page:2")
        self.assertIn("LABEL", result["text"])
        self.assertTrue(any(word["width"] > 0 for word in result["words"]))
        self.assertEqual(invoke("ocr", self.path, "scan", "--page", 1)["words"], [])
        error = invoke("ocr", self.path, "scan", "--page", 3, fails=True)
        self.assertNotIn("private", error)
        self.assertNotIn(str(self.root), error)
