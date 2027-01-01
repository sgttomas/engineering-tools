"""Local readers and portable snapshots of individually approved search hits."""

from __future__ import annotations

import hashlib
import unicodedata
from html import escape
from pathlib import Path

from .inventory import label, read_json, separate_files
from .library import Evidence, load
from .model import LibraryError
from .output import fresh_directory, write_json


def _passages(rows: object, *, selection: bool = False) -> list[dict]:
    fields = {"public_label", "text"}
    if selection:
        fields.update({"citation", "allow"})
    if not isinstance(rows, list) or not rows:
        raise LibraryError("Expected a nonempty excerpt list")
    entries = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != fields:
            raise LibraryError("Unexpected or missing excerpt field")
        title = label(row["public_label"])
        canonical = unicodedata.normalize("NFC", " ".join(title.split()))
        displayed = unicodedata.normalize("NFC", canonical.casefold())
        if displayed in seen:
            raise LibraryError("Use distinct public labels")
        seen.add(displayed)
        text = row["text"]
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise LibraryError("Expected nonblank excerpt text without null bytes")
        entries.append({"public_label": title, "text": text})
    return entries


def _selected(inventory: Path, selection: Path, purpose: str) -> list[dict]:
    sources = load(inventory)
    separate_files(inventory.parent, sources, selection)
    rows = read_json(selection)
    entries = _passages(rows, selection=True)
    for row in rows:
        allow = row["allow"]
        if (
            not isinstance(allow, list)
            or purpose not in allow
            or any(item not in ("publish", "bundle") for item in allow)
            or len(set(allow)) != len(allow)
        ):
            raise LibraryError("Each excerpt must explicitly permit this output")

    permitted = (source for source in sources if "search" in source.uses)
    evidence = Evidence(inventory.parent, permitted)
    seen = set()
    for row in rows:
        ref = row["citation"]
        evidence.check(ref, row["text"])
        key = (ref["source"], ref["location"])
        if key in seen:
            raise LibraryError("Duplicate excerpt location")
        seen.add(key)
    return entries


_HEAD = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';
    base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Selected references</title>
<style>
body { margin: 0 auto; max-width: 50rem; padding: 1.5rem; color: #173347;
       font: 1rem/1.6 system-ui, sans-serif; overflow-wrap: anywhere }
a { color: #00665c; text-underline-offset: .18em }
h1, h2 { font: bold 2.4rem/1.2 Georgia, serif }
h2 { font-size: 1.5rem; margin-top: 0 }
header { border-top: .4rem solid #00665c }
nav { background: #edf5f4; padding: .5rem 1rem; margin-bottom: 2rem }
article { border-top: 1px solid #adc6c4; padding: 1.5rem 0 }
article:target { border-color: #00665c }
.excerpt { white-space: pre-wrap; font-family: monospace; margin-bottom: 1rem }
@media print { nav, a { display: none } article { break-inside: avoid } }
</style></head>
<body><header id="top"><h1>Selected references</h1>
<p>Use Find in your browser to search these excerpts.
Check the original before relying on a value.</p>
</header>
"""


def _reader(entries: list[dict]) -> bytes:
    links, articles = [], []
    for number, entry in enumerate(entries, 1):
        title = escape(entry["public_label"])
        text = escape(entry["text"]).replace("\r", "&#13;")
        links.append(f'<li><a href="#entry-{number}"><bdi>{title}</bdi></a></li>')
        articles.append(
            f'<article id="entry-{number}"><h2>{number}. <bdi>{title}</bdi></h2>'
            f'<div class="excerpt" dir="auto">{text}</div>'
            '<a href="#top">Back to contents</a></article>'
        )
    page = [
        _HEAD,
        '<nav aria-label="Contents"><ol>',
        *links,
        "</ol></nav><main>",
        *articles,
        "</main></body></html>",
    ]
    try:
        return "\n".join(page).encode("utf-8")
    except UnicodeError:
        raise LibraryError("Invalid Unicode in excerpt") from None


_FILES = ("index.html", "passages.json")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(directory: Path) -> dict:
    return {"version": 1, "files": {name: _digest(directory / name) for name in _FILES}}


def _create(inventory: Path, selection: Path, target: Path, purpose: str) -> dict:
    entries = _selected(inventory, selection, purpose)
    try:
        with fresh_directory(target) as directory:
            reader = directory / "index.html"
            with reader.open("xb") as stream:
                reader.chmod(0o600)
                stream.write(_reader(entries))
            if purpose == "publish":
                return {"excerpts": len(entries), "reader_sha256": _digest(reader)}
            write_json(directory / "passages.json", entries)
            manifest = directory / "manifest.json"
            write_json(manifest, _manifest(directory))
            for path in (reader, directory / "passages.json", manifest):
                path.chmod(0o400)
            return {"excerpts": len(entries), "manifest_sha256": _digest(manifest)}
    except OSError:
        raise LibraryError("Cannot write local reference output") from None


def publish(inventory: Path, selection: Path, target: Path) -> dict:
    """Create a standalone local HTML reader."""
    return _create(inventory, selection, target, "publish")


def bundle(inventory: Path, selection: Path, target: Path) -> dict:
    """Create a portable reader with machine-readable passages and checksums."""
    return _create(inventory, selection, target, "bundle")


def check_bundle(directory: Path, *, sha256: str | None = None, query: str | None = None) -> dict:
    """Check the entire snapshot before returning any optional literal matches."""
    if query is not None and (not isinstance(query, str) or not query.strip()):
        raise LibraryError("Provide a nonblank search phrase")
    try:
        if directory.is_symlink() or not directory.is_dir():
            raise LibraryError("Expected a local bundle directory")
        files = list(directory.iterdir())
        if {p.name for p in files} != {*_FILES, "manifest.json"} or any(
            p.is_symlink() or not p.is_file() for p in files
        ):
            raise LibraryError("Expected exactly the three regular bundle files")
        manifest = directory / "manifest.json"
        digest = _digest(manifest)
        if sha256 is not None and sha256 != digest:
            raise LibraryError("Bundle manifest differs from the expected fingerprint")
        record = read_json(manifest)
        if (
            not isinstance(record, dict)
            or type(record.get("version")) is not int
            or record != _manifest(directory)
        ):
            raise LibraryError("Invalid bundle manifest or file fingerprint")
        entries = _passages(read_json(directory / "passages.json"))
        if _reader(entries) != (directory / "index.html").read_bytes():
            raise LibraryError("Reader does not reproduce the bundled passages")
    except OSError:
        raise LibraryError("Cannot read bundle files") from None
    result = {"excerpts": len(entries), "manifest_sha256": digest}
    if query is not None:
        needle = query.casefold()
        result["matches"] = [row for row in entries if needle in row["text"].casefold()]
    return result


def register(commands):
    for name, handler, summary in (
        ("publish", _publish, "Create a local HTML reader from approved excerpts"),
        ("bundle", _bundle, "Create a portable read-only snapshot from approved excerpts"),
    ):
        sub = commands.add_parser(name, help=summary, description=summary)
        sub.add_argument("inventory", type=Path)
        sub.add_argument("selection", type=Path, help="Approved excerpts and exact citations")
        sub.add_argument("output", type=Path, help="New directory in an existing local folder")
        sub.set_defaults(handler=handler)
    summary = "Verify an offline snapshot and optionally search its excerpt text"
    sub = commands.add_parser("check-bundle", help=summary, description=summary)
    sub.add_argument("directory", type=Path)
    sub.add_argument("--sha256", help="Expected SHA-256 of manifest.json from a trusted copy")
    sub.add_argument("--query", help="Return passages containing this literal phrase")
    sub.set_defaults(handler=_check)


def _publish(args):
    return publish(args.inventory, args.selection, args.output)


def _bundle(args):
    return bundle(args.inventory, args.selection, args.output)


def _check(args):
    return check_bundle(args.directory, sha256=args.sha256, query=args.query)
