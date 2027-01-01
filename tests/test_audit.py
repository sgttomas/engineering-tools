"""Held-out examples and training records must be checked at their sources."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.audit import audit
from englib.inventory import parse_inventory, pin, read_json
from englib.library import citation, load
from englib.model import LibraryError
from tests.test_workflow import DEMO, invoke


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.sources = load(DEMO / "inventory.json")
        self.train = read_json(DEMO / "training.json")
        self.test = read_json(DEMO / "evaluation.json")
        self.groups = {"training": self.train, "evaluation": self.test}

    def test_clean_example(self):
        report = invoke(
            "audit", DEMO / "inventory.json", DEMO / "training.json", DEMO / "evaluation.json"
        )
        self.assertFalse(report["requires_review"])

    def test_unknown_assignment_and_answer_refused(self):
        with self.assertRaises(LibraryError):
            audit(DEMO, self.sources, {"training": self.test, "evaluation": self.test})
        self.train[0]["answer"] = "other"
        with self.assertRaises(LibraryError):
            audit(DEMO, self.sources, self.groups)

    def test_normalization_and_no_output_of_keys(self):
        self.train[0].update(
            id=self.test[0]["id"], question="which MARKER is recorded for run one!"
        )
        result = audit(DEMO, self.sources, self.groups)
        self.assertTrue(result["requires_review"])
        self.assertEqual(result["pairs"][0]["counts"], {"question": 1, "id": 1})
        self.assertNotIn("marker", json.dumps(result))
        self.train[0]["question"] = "Check  Ａｍｂｅｒ instead."
        result = audit(DEMO, self.sources, self.groups)
        self.assertEqual(result["pairs"][0]["counts"], {"id": 1, "answer_in_prompt": 1})
        self.assertNotIn("Amber", json.dumps(result))

    def test_long_copy_across_files_and_development(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            rows = []
            for i, group in enumerate(("evaluation", "development", "training")):
                key = f"s{i}"
                (root / f"{key}.txt").write_text(f"{i}: one two three four five six seven eight.")
                rows.append(
                    {
                        "id": key,
                        "family": key,
                        "revision": "1",
                        "path": key + ".txt",
                        "uses": [group],
                    }
                )
            sources = pin(root, parse_inventory({"version": 1, "sources": rows}))
            groups = {
                next(iter(s.uses)): [
                    {
                        "id": s.id,
                        "answer": (root / s.path).read_text(),
                        "question": "Read " + s.id,
                        "citation": citation(s, "line:1"),
                    }
                ]
                for s in sources
            }
            result = audit(root, sources, groups)
        self.assertEqual(len(result["pairs"]), 3)
        self.assertTrue(all(r["counts"] == {"shared_span": 1} for r in result["pairs"]))
