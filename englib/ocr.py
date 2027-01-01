"""Offline OCR of one pinned source page. All readings need human review."""

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import inventory, library
from .model import LibraryError

_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)
_MAX_BYTES = 64 * 1024 * 1024
_MAX_PAGE = 999_999
_PDF_EDGE = 2500


def _invoke(program: str, options: list[str], data: bytes) -> tuple[bytes, bool]:
    """Pipe bytes to fixed local commands. Never pass inventory paths or IDs."""
    tool = shutil.which(program)
    if not tool:
        raise LibraryError(f"OCR requires a local installation of {program}")
    nice = shutil.which("nice")
    command = ([nice, "-n", "10"] if nice else []) + [tool, *options]
    try:
        result = subprocess.run(
            command,
            input=data,
            capture_output=True,
            env=dict(os.environ, OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1"),
            check=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise LibraryError(f"{program} exceeded the OCR time limit") from None
    except (OSError, subprocess.SubprocessError):
        raise LibraryError(f"{program} could not process the selected page") from None
    return result.stdout, bool(result.stderr)


def _dimensions(suffix: str, data: bytes) -> tuple[int, int]:
    """Check the image signature and dimensions before allowing image decoding."""
    if suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"):
        if len(data) >= 24:
            return int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
    if suffix in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8"):
        # JPEG tables and metadata precede the frame carrying the dimensions.
        pos = 2
        while pos + 4 <= len(data) and data[pos] == 0xFF:
            marker = data[pos + 1]
            length = int.from_bytes(data[pos + 2 : pos + 4])
            if length < 2 or pos + 2 + length > len(data) or marker in (0xDA, 0xD9):
                break
            if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
                height = int.from_bytes(data[pos + 5 : pos + 7])
                width = int.from_bytes(data[pos + 7 : pos + 9])
                return width, height
            pos += length + 2
    raise LibraryError("Expected a PNG or JPEG image")


def word_flags(text: str, confidence: float) -> list[str]:
    flags = []
    if confidence < 80:
        flags.append("low_confidence")
    if not re.fullmatch("[a-zA-Z]+", text):
        flags.append("number_or_symbol")
    return flags


def _read_tsv(data: bytes, width: int, height: int) -> tuple[list[dict], str]:
    """Preserve Tesseract reading order and use the complete line identity."""
    if len(data) > 8 * 1024 * 1024:
        raise LibraryError("OCR result exceeds the size limit")
    words = []
    lines = []
    previous = None
    try:
        header, page, *rows = data.decode("utf-8").splitlines()
        # Each Tesseract invocation sees one image, always numbered 1.
        if header != _HEADER or page != f"1\t1\t0\t0\t0\t0\t0\t0\t{width}\t{height}\t-1\t":
            raise ValueError
        for row in rows:
            fields = row.split("\t")  # Literal quotes are part of the reading.
            if len(fields) != 12 or fields[1] != "1":
                raise ValueError
            if fields[0] in {"2", "3", "4"} and not fields[11]:
                continue
            if fields[0] != "5":
                raise ValueError
            block, paragraph, line, number, left, top, w, h = map(int, fields[2:10])
            confidence = float(fields[10])
            if (
                min(block, paragraph, line, number, w, h) < 1
                or min(left, top) < 0
                or left + w > width
                or top + h > height
                or not 0 <= confidence <= 100
            ):
                raise ValueError
            text = fields[11]
            if not text.strip():
                continue
            if len(words) >= 50_000 or not text.isprintable():
                raise ValueError
            identity = (block, paragraph, line)
            if identity != previous:
                lines.append([])
                previous = identity
            lines[-1].append(text)
            flags = word_flags(text, confidence)
            words.append(
                {
                    "text": text,
                    "left": left,
                    "top": top,
                    "width": w,
                    "height": h,
                    "confidence": confidence,
                    "line": len(lines),
                    "order": len(words) + 1,
                    "flags": flags,
                }
            )
    except ValueError:
        raise LibraryError("Invalid or excessive OCR word data") from None
    return words, "\n".join(" ".join(line) for line in lines)


def recognize(inventory_path: Path, source_id: str, page: int) -> dict:
    """Transcribe an explicitly selected physical page for search and review."""
    if type(page) is not int or not 1 <= page <= _MAX_PAGE:
        raise LibraryError("Expected a positive page number of at most six digits")
    sources = library.load(inventory_path)
    source = next((s for s in sources if s.id == source_id and "search" in s.uses), None)
    if source is None:
        raise LibraryError("Source is unknown or unavailable for search")
    suffix = Path(source.path or "").suffix.lower()
    if suffix not in {".pdf", ".png", ".jpg", ".jpeg"}:
        raise LibraryError("Select a PDF, PNG or JPEG source for OCR")
    if suffix != ".pdf" and page != 1:
        raise LibraryError("Select page 1 for a single image")
    data = inventory.read_pinned(inventory_path.parent, source, max_bytes=_MAX_BYTES)
    flags = set()
    if suffix == ".pdf":
        data, warning = _invoke(
            "pdftoppm",
            [
                "-f",
                str(page),
                "-l",
                str(page),
                "-singlefile",
                "-scale-to",
                str(_PDF_EDGE),
                "-gray",
                "-png",
                "-",
            ],
            data,
        )
        suffix = ".png"
        if warning:
            flags.add("renderer_warning")
    width, height = _dimensions(suffix, data)
    if min(width, height) < 1 or max(width, height) > 12_000 or width * height > 16_000_000:
        raise LibraryError("Image dimensions outside OCR limits")
    tsv, warning = _invoke(
        "tesseract",
        ["stdin", "stdout", "-l", "eng", "--dpi", "300", "-c", "tessedit_create_tsv=1"],
        data,
    )
    if warning:
        flags.add("ocr_warning")
    words, text = _read_tsv(tsv, width, height)
    if not words:
        flags.add("no_words")
    for word in words:
        flags.update(word["flags"])
    return {
        "citation": library.citation(source, f"page:{page}"),
        "width": width,
        "height": height,
        "text": text,
        "words": words,
        "flags": sorted(flags),
    }


def run(args: argparse.Namespace) -> dict:
    if len(args.page) != 1 or not re.fullmatch("[1-9][0-9]{0,5}", args.page[0]):
        raise LibraryError("Select one positive page number of at most six digits")
    return recognize(args.inventory, args.source, int(args.page[0]))


def register(commands) -> None:
    summary = "Read one pinned PDF or image page offline with Tesseract for human review"
    sub = commands.add_parser("ocr", help=summary, description=summary, allow_abbrev=False)
    sub.add_argument("inventory", type=Path)
    sub.add_argument("source", help="Source ID with search permission")
    sub.add_argument(
        "--page", action="append", required=True, metavar="N", help="Physical page, starting at 1"
    )
    sub.set_defaults(handler=run)
