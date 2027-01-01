"""Use invented local sources to exercise every command and its refusal cases."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib.cli import main
from englib.dataset import examples
from englib.inventory import parse_inventory, pin, read_json, to_inventory
from englib.library import load
from englib.model import LibraryError

DEMO = Path(__file__).resolve().parents[1] / "examples"


def invoke(*args, fails=False):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = main(list(map(str, args)))
    if fails:
        if status != 2 or out.getvalue() or not err.getvalue().startswith("englib: "):
            raise AssertionError("Expected refusal without partial output")
        return err.getvalue()
    if status != 0 or err.getvalue():
        raise AssertionError(err.getvalue())
    return json.loads(out.getvalue())


class InventoryTests(unittest.TestCase):
    def test_invalid_records(self):
        valid = {"id": "x", "revision": "1", "family": "a"}
        invalid_fields = [
            {"uses": ["train"]},
            {"uses": "search"},
            {"uses": ["search", "search"]},
            {"uses": [False]},
            {"related": ["x"]},
            {"related": ["missing"]},
            {"revision": 2},
            {"family": ""},
            {"title": "  "},
            {"id": None},
            {"sha256": "f" * 63},
            {"sha256": "Z" * 64},
            {"typo": True},
        ]
        for extra in invalid_fields:
            with self.subTest(extra=extra), self.assertRaises(LibraryError):
                parse_inventory({"version": 1, "sources": [valid | extra]})
        for version in (None, 1.0, True, "1", 2):
            with self.subTest(version=version), self.assertRaises(LibraryError):
                parse_inventory({"version": version, "sources": [valid]})
        for records in ([valid, valid], [valid | {"path": "a"}, valid | {"id": "y", "path": "a"}]):
            with self.assertRaises(LibraryError):
                parse_inventory({"version": 1, "sources": records})

    def test_path_boundaries(self):
        for name in [
            "../private",
            ".",
            "/absolute",
            "a//b",
            "a/../b",
            "a/./b",
            "x/",
            "C:/data",
            "file:doc",
            r"a\b",
        ]:
            with self.subTest(name=name), self.assertRaises(LibraryError):
                parse_inventory(
                    {
                        "version": 1,
                        "sources": [{"id": "a", "family": "f", "revision": "R", "path": name}],
                    }
                )

    def test_duplicate_json_keys_and_bad_input(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            for invalid in ('{"uses":[],"uses":["training"]}', "NaN", "{", "1" * 5000):
                path.write_text(invalid)
                with self.assertRaises(LibraryError):
                    read_json(path)

    def test_pins_and_symlinks(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            folder_a = root / "a"
            folder_a.mkdir()
            file = folder_a / "sample.txt"
            file.write_text("Invented value")
            (root / "other").symlink_to(folder_a, target_is_directory=True)
            (root / "link").symlink_to(file)
            for name in ("link", "other/sample.txt", "missing", "a"):
                sources = parse_inventory(
                    {
                        "version": 1,
                        "sources": [
                            {
                                "id": "s",
                                "family": "f",
                                "revision": "R",
                                "path": name,
                                "uses": ["search"],
                            }
                        ],
                    }
                )
                with self.subTest(name=name), self.assertRaises(LibraryError):
                    pin(root, sources)

    def test_omitted_uses_never_opened(self):
        inventory = {
            "version": 1,
            "sources": [{"id": "hidden", "family": "a", "revision": "1", "path": "missing.txt"}],
        }
        sources = parse_inventory(inventory)
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            self.assertEqual(pin(DEMO, sources), sources)
        self.assertEqual(parse_inventory(to_inventory(sources)), sources)


class WorkflowTests(unittest.TestCase):
    inventory = DEMO / "inventory.json"

    def test_inspection_and_split_do_not_require_originals(self):
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            summary = invoke("inspect", self.inventory)
            split = invoke("split", self.inventory)
        self.assertEqual(summary["excluded"], 1)
        self.assertEqual(summary["permitted"]["search"], 2)
        self.assertEqual(
            split, {"manual-1": "training", "manual-2": "training", "test-sheet-1": "evaluation"}
        )

    def test_search_and_verify(self):
        hits = invoke("search", self.inventory, "PANEL label")
        self.assertEqual([h["citation"]["revision"] for h in hits], ["A", "B"])
        self.assertEqual(invoke("search", self.inventory, "Amber"), [])
        self.assertEqual(invoke("search", self.inventory, " Indigo. "), [])
        self.assertEqual(len(invoke("search", self.inventory, " Indigo.")), 1)
        invoke("search", self.inventory, "   ", fails=True)
        self.assertNotIn(".txt", json.dumps(hits))
        with TemporaryDirectory() as folder:
            file = Path(folder) / "hits.json"
            file.write_text(json.dumps(hits))
            self.assertEqual(invoke("verify", self.inventory, file), {"matched": 2})
            hits[1]["text"] = hits[0]["text"]
            file.write_text(json.dumps(hits))
            invoke("verify", self.inventory, file, fails=True)
            trial = read_json(DEMO / "evaluation.json")[0]
            file.write_text(json.dumps([{"text": trial["answer"], "citation": trial["citation"]}]))
            with patch("englib.inventory._read_file", side_effect=AssertionError):
                invoke("verify", self.inventory, file, fails=True)

    @unittest.skipUnless(find_spec("openpyxl"), "requires openpyxl")
    def test_sheet_title_is_an_exact_location_even_with_nonbreaking_space(self):
        from openpyxl import Workbook

        with TemporaryDirectory() as folder:
            root = Path(folder)
            book = Workbook()
            book.active.title = "Run\u00a01"
            book.active["B2"] = "Blue"
            book.save(root / "book.xlsx")
            book.close()
            inventory = root / "inventory.json"
            row = {
                "id": "book",
                "revision": "1",
                "family": "f",
                "path": "book.xlsx",
                "uses": ["search", "training"],
            }
            inventory.write_text(json.dumps({"version": 1, "sources": [row]}))
            inventory.write_text(json.dumps(invoke("pin", inventory)))
            hits = invoke("search", inventory, "Blue")
            evidence = root / "hits.json"
            evidence.write_text(json.dumps(hits))
            ref = hits[0]["citation"]
            self.assertEqual(ref["location"], "'Run\u00a01'!B2")
            self.assertEqual(invoke("verify", inventory, evidence), {"matched": 1})
            record = {"id": "q", "question": "Which colour?", "citation": ref, "answer": "Blue"}
            self.assertEqual(examples(root, load(inventory), [record])[0]["answer"], "Blue")
            ref["location"] = "'Run 1'!B2"
            evidence.write_text(json.dumps(hits))
            invoke("verify", inventory, evidence, fails=True)

    def test_pinning_and_stale_files(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "s.txt"
            source.write_text("DistinctiveText")
            path = root / "inventory.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sources": [
                            {
                                "id": "secret-name",
                                "revision": "1",
                                "family": "f",
                                "path": "s.txt",
                                "uses": ["search", "training"],
                            },
                            {"id": "x", "revision": "1", "family": "a", "path": "absent.txt"},
                        ],
                    }
                )
            )
            invoke("split", path, fails=True)
            invoke("search", path, "DistinctiveText", fails=True)
            pinned = invoke("pin", path)
            self.assertNotIn("sha256", pinned["sources"][1])
            path.write_text(json.dumps(pinned))
            self.assertEqual(invoke("pin", path), pinned)
            self.assertEqual(len(invoke("search", path, "text")), 1)
            source.write_text("RevisedText")
            for args in (("search", path, "text"), ("pin", path)):
                error = invoke(*args, fails=True)
                for marker in ("RevisedText", "DistinctiveText", "secret-name", "s.txt", str(root)):
                    self.assertNotIn(marker, error)

    def test_examples_respect_declared_purpose(self):
        result = invoke("examples", self.inventory, DEMO / "training.json")
        self.assertEqual(result[0]["answer"], "The panel label is Violet.")
        self.assertEqual(result[0]["citations"][0]["location"], "line:2")
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            invoke(
                "examples",
                self.inventory,
                DEMO / "training.json",
                "--purpose",
                "development",
                fails=True,
            )
            invoke("examples", self.inventory, DEMO / "evaluation.json", fails=True)
            with self.assertRaises(LibraryError):
                examples(
                    DEMO,
                    load(self.inventory),
                    read_json(DEMO / "evaluation.json"),
                    purpose="evaluation",
                )

    def test_reject_broken_evidence_and_partial_output(self):
        good = read_json(DEMO / "training.json")[0]
        for change in (
            {"sha256": "0" * 64},
            {"revision": "C"},
            {"location": "line:1"},
            {"source": "note-1"},
        ):
            with self.subTest(change=change), self.assertRaises(LibraryError):
                examples(
                    DEMO, load(self.inventory), [good | {"citation": good["citation"] | change}]
                )
        with TemporaryDirectory() as folder:
            file = Path(folder) / "tasks.json"
            for bad in (
                good,
                good | {"id": "other", "answer": "wrong"},
                good | {"id": "other", "extra": 0},
            ):
                file.write_text(json.dumps([good, bad]))
                err = invoke("examples", self.inventory, file, fails=True)
                self.assertNotIn("Violet", err)

    def test_score_is_bound_to_the_evaluation_file(self):
        score = invoke("score", self.inventory, DEMO / "evaluation.json", DEMO / "predictions.json")
        self.assertEqual(score["passed"], 1)
        self.assertNotIn("Amber", json.dumps(score))
        invoke(
            "score", self.inventory, DEMO / "training.json", DEMO / "predictions.json", fails=True
        )
        with TemporaryDirectory() as folder:
            file = Path(folder) / "predictions.json"
            prediction = read_json(DEMO / "predictions.json")
            prediction[0]["citations"][0]["location"] = "cell:B3"
            file.write_text(json.dumps(prediction))
            bad = invoke("score", self.inventory, DEMO / "evaluation.json", file)
            self.assertEqual(bad["answer_matches"], 1)
            self.assertEqual(bad["passed"], 0)
