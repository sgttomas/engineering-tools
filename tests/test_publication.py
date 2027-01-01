"""Exercise local publishing and snapshots with invented passages."""

import argparse
import hashlib
import json
import unittest
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib import publication
from englib.inventory import read_json
from englib.library import load, search
from englib.model import LibraryError


def command(*arguments):
    parser = argparse.ArgumentParser()
    publication.register(parser.add_subparsers(required=True))
    args = parser.parse_args(list(map(str, arguments)))
    return args.handler(args)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inventory = self.root / "inventory.json"
        self.selection = self.root / "selection.json"
        self.output = self.root / "edition"
        self.source = self.root / "private-file.txt"
        self.source.write_text(
            'Approved <script>alert("A&B")</script>\nConfidential line\nApproved café  \n',
            encoding="utf-8",
        )
        self.record = {
            "id": "private-id",
            "family": "private-family",
            "revision": "private-revision",
            "title": "private-title",
            "path": self.source.name,
            "uses": ["search", "training"],
            "sha256": digest(self.source),
        }
        self.data = {"version": 1, "sources": [self.record]}
        self.save_inventory()
        hits = search(self.root, load(self.inventory), "Approved")
        self.rows = [
            hit | {"public_label": title, "allow": ["publish", "bundle"]}
            for hit, title in zip(hits, ['A</a><img src="x">', "B"], strict=True)
        ]
        self.selection.write_text(json.dumps(self.rows))
        # This searchable source is outside the selection and cannot be opened.
        self.data["sources"].append(self.record | {"id": "other", "path": "missing.txt"})
        self.save_inventory()

    def save_inventory(self):
        self.inventory.write_text(json.dumps(self.data))

    def create(self, name):
        return command(name, self.inventory, self.selection, self.output)

    def test_standalone_reader_and_bundle_disclose_only_selected_fields(self):
        result = self.create("publish")
        reader = self.output / "index.html"
        self.assertEqual(result, {"excerpts": 2, "reader_sha256": digest(reader)})
        self.assertEqual(list(self.output.iterdir()), [reader])
        page = reader.read_text(encoding="utf-8")
        self.assertIn('href="#entry-2"', page)
        self.assertIn('id="entry-2"', page)
        self.assertIn('href="#top"', page)
        self.assertIn("default-src 'none'", page)
        self.assertIn(escape(self.rows[0]["public_label"]), page)
        self.assertIn(escape(self.rows[0]["text"]), page)
        self.assertNotIn("<script", page)
        self.assertNotIn("<img", page)
        self.output = self.root / "snapshot"
        result = self.create("bundle")
        self.assertEqual(result["manifest_sha256"], digest(self.output / "manifest.json"))
        self.assertEqual(reader.read_bytes(), (self.output / "index.html").read_bytes())
        expected = [{"public_label": r["public_label"], "text": r["text"]} for r in self.rows]
        self.assertEqual(read_json(self.output / "passages.json"), expected)
        hidden_fields = ("private-", "Confidential", "line:1", digest(self.source), str(self.root))
        for path in self.output.iterdir():
            self.assertFalse(path.stat().st_mode & 0o222)
            text = path.read_text(encoding="utf-8")
            for hidden in hidden_fields:
                self.assertNotIn(hidden, text)
        self.source.unlink()
        self.selection.unlink()
        self.inventory.unlink()
        self.assertEqual(command("check-bundle", self.output), result)
        found = command(
            "check-bundle", self.output, "--sha256", result["manifest_sha256"], "--query", "CAFÉ"
        )
        self.assertEqual(found["matches"], [expected[1]])
        self.assertEqual(publication.check_bundle(self.output, query="Confidential")["matches"], [])
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output, query="  ")

    def test_permissions_are_independent_and_checked_before_source_reads(self):
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            for name, other in [("bundle", "publish"), ("publish", "bundle")]:
                for value in ([other], [], True, name, [name, 1], [name, "other"], [name, name]):
                    rows = [self.rows[0], self.rows[1] | {"allow": value}]
                    self.selection.write_text(json.dumps(rows))
                    with self.subTest(value=value), self.assertRaises(LibraryError):
                        self.create(name)
            self.selection.write_text(json.dumps(self.rows))
            self.record["uses"] = ["training"]
            self.save_inventory()
            for name in ("publish", "bundle"):
                with self.assertRaises(LibraryError):
                    self.create(name)
            self.assertFalse(self.output.exists())

    def test_exact_source_revision_pin_passage_and_selection_schema(self):
        good = self.rows[0]
        bad_inputs = [
            [],
            good,
            [{"citation": good["citation"], "text": good["text"]}],
            [good | {"extra": "private"}],
            [good | {"public_label": " "}],
            [good, self.rows[1] | {"public_label": good["public_label"]}],
            [good, good | {"public_label": "new"}],
            [good | {"text": "not verbatim"}],
        ]
        for change in (
            {"source": "unknown"},
            {"revision": "another"},
            {"sha256": "a" * 64},
            {"location": "line:2"},
            {"extra": 0},
        ):
            bad_inputs.append([good | {"citation": good["citation"] | change}])
        for rows in bad_inputs:
            self.selection.write_text(json.dumps(rows))
            with self.subTest(rows=rows), self.assertRaises(LibraryError):
                self.create("bundle")
            self.assertFalse(self.output.exists())
        self.selection.write_text(json.dumps(self.rows))
        del self.record["sha256"]
        self.save_inventory()
        with self.assertRaises(LibraryError):
            self.create("publish")
        self.record["sha256"] = digest(self.source)
        self.save_inventory()
        # Even a change outside the approved passages invalidates the source pin.
        self.source.write_bytes(self.source.read_bytes() + b"private-addition")
        for name in ("publish", "bundle"):
            with self.assertRaises(LibraryError) as raised:
                self.create(name)
            self.assertNotIn("private", str(raised.exception))
            self.assertFalse(self.output.exists())

    def test_refuse_overwrite_and_cleanup_after_write_failure(self):
        with patch("englib.publication.write_json", side_effect=OSError("private path")):
            with self.assertRaises(LibraryError) as raised:
                self.create("bundle")
            self.assertNotIn("private", str(raised.exception))
            self.assertFalse(self.output.exists())
        self.output.mkdir()
        keep = self.output / "index.html"
        keep.write_text("keep")
        for name in ("publish", "bundle"):
            with self.assertRaises(LibraryError):
                self.create(name)
            self.assertEqual(keep.read_text(), "keep")

    def test_detect_extra_files_symlinks_changed_bytes_and_rewritten_manifest(self):
        result = self.create("bundle")
        extra = self.output / "extra"
        extra.touch()
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output)
        extra.unlink()
        reader = self.output / "index.html"
        moved = reader.rename(self.root / "outside")
        reader.symlink_to(moved)
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output)
        reader.unlink()
        moved.rename(reader)
        reader.chmod(0o600)
        reader.write_text("changed")
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output, query="approved")
        path = self.output / "manifest.json"
        manifest = read_json(path)
        manifest["files"]["index.html"] = digest(reader)
        path.chmod(0o600)
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(LibraryError, "expected fingerprint"):
            publication.check_bundle(self.output, sha256=result["manifest_sha256"])
        with self.assertRaisesRegex(LibraryError, "Reader"):
            publication.check_bundle(self.output)

    def test_reject_malformed_snapshot_even_with_recomputed_file_hashes(self):
        self.create("bundle")
        manifest = self.output / "manifest.json"
        path = self.output / "passages.json"
        path.chmod(0o600)
        manifest.chmod(0o600)
        data = read_json(manifest)
        data["version"] = True
        manifest.write_text(json.dumps(data))
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output)
        data["version"] = 1
        path.write_text(json.dumps(self.rows))
        data["files"]["passages.json"] = digest(path)
        manifest.write_text(json.dumps(data))
        with self.assertRaises(LibraryError):
            publication.check_bundle(self.output, query="approved")
