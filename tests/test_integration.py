"""Exercise the same command boundaries used by a local collection owner."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from englib.cli import main
from englib.inventory import read_json
from englib.model import LibraryError
from englib.output import fresh_directory, write_json
from tests.test_workflow import invoke


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_demo_needs_neither_existing_sources_nor_models(self):
        with patch("englib.tuning._base", side_effect=AssertionError):
            result = invoke("demo")
        self.assertFalse(result["model_fitted"])
        self.assertFalse(result["overlap_review_required"])
        self.assertEqual(result["training_examples"], 16)
        self.assertEqual(result["operator"]["training_steps"], 10)

    def test_synthetic_study(self):
        study = self.root / "study"
        invoke("synthetic", study, "--count", 2)
        path = study / "inventory.json"
        keys = study / "private/evaluation.json"
        training = self.root / "local-questions.json"
        write_json(training, invoke("questions", path))
        records = invoke("examples", path, training)
        heldout = read_json(keys)
        self.assertFalse({r["id"] for r in records} & {r["id"] for r in heldout})
        self.assertFalse(invoke("audit", path, training, keys)["requires_review"])
        self.assertEqual(invoke("fine-tune", path, training)["plan"]["examples"], len(records))
        self.assertEqual(invoke("benchmark", path, keys, "--k", 1)["queries"], len(heldout))
        jobs = invoke("teachers", path, training, "--teacher", "left", "--teacher", "right")
        self.assertEqual(len(jobs), 2 * len(records))
        self.assertTrue(all("answer" not in job for job in jobs))
        candidate = study / "candidate/questions.json"
        roster = invoke("roster-hash", candidate)
        self.assertTrue(all(set(r) == {"question", "id"} for r in read_json(candidate)))
        write_json(
            self.root / "a",
            {"configuration": "a", "roster_sha256": roster["roster_sha256"], "records": []},
        )
        write_json(
            self.root / "b",
            {
                "configuration": "b",
                "roster_sha256": roster["roster_sha256"],
                "records": [{"id": heldout[0]["id"], "answer": None, "citations": []}],
            },
        )
        compared = invoke("compare-models", path, keys, self.root / "a", self.root / "b")
        self.assertEqual(compared["paired"]["neither_passed"], len(heldout))
        invoke("examples", path, keys, fails=True)
        # When the owner adds a relationship across partitions, every training
        # consumer must refuse the now-inconsistent plan on the next invocation.
        data = read_json(path)
        data["sources"][0]["related"] = [heldout[0]["citation"]["source"]]
        path.write_text(json.dumps(data))
        for cmd, args in (
            ("audit", [keys]),
            ("teachers", ["--teacher", "demo"]),
            ("fine-tune", []),
        ):
            invoke(cmd, path, training, *args, fails=True)

    def test_training_kit_to_operator_corpus(self):
        kit = self.root / "kit"
        report = invoke("swbpipe-kit", "prepare", kit)
        saved = self.root / "practice.json"
        params = [
            "corpus",
            kit / "inventory.json",
            saved,
            "--manual",
            "guide",
            "--operations",
            "operations",
            "--interactions",
            "lessons",
        ]
        result = invoke(*params)
        self.assertEqual(result["examples"], 2 * report["training_episodes"])
        with patch("englib.tuning._base", side_effect=AssertionError):
            planned = invoke("tune-operator", kit / "inventory.json", *params[3:])
        self.assertEqual(planned["plan"]["target"], "next_action")
        self.assertEqual(planned["plan"]["examples"], result["examples"])
        self.assertFalse(planned["fitted"])
        data = read_json(saved)
        self.assertTrue(all("task" not in row for row in data["examples"]))
        self.assertEqual(data["purpose"], "training")
        invoke(*params, fails=True)
        self.assertEqual(read_json(saved), data)
        (kit / "guide.txt").write_text("The model guide changed.")
        other = self.root / "stale.json"
        params[2] = other
        invoke(*params, fails=True)
        self.assertFalse(other.exists())
        invoke("tune-operator", kit / "inventory.json", *params[3:], fails=True)

    def test_argument_errors_do_not_echo_paths_or_values(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as result:
            main(["benchmark", "inventory", "questions", "--k", "private-filename"])
        self.assertEqual(result.exception.code, 2)
        self.assertNotIn("private-filename", err.getvalue())

    def test_partial_outputs_cleaned_and_existing_ones_left_alone(self):
        out = self.root / "out"
        with self.assertRaises(RuntimeError), fresh_directory(out) as pending:
            write_json(pending / "file.json", [])
            raise RuntimeError()
        self.assertFalse(out.exists())
        out.mkdir()
        write_json(out / "kept.json", {"value": 1})
        with self.assertRaises(LibraryError), fresh_directory(out):
            self.fail("Unexpectedly replaced an output")
        with self.assertRaises(LibraryError):
            write_json(out / "kept.json", {})
        self.assertEqual(read_json(out / "kept.json"), {"value": 1})
