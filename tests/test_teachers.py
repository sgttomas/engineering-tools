"""Synthetic local adapters and response batches for checked preference selection."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib.cli import parser, run
from englib.inventory import parse_inventory, read_json, read_pinned
from englib.library import citation
from englib.model import LibraryError
from englib.teachers import assemble, coordinate, tasks


def command(*args):
    return run(parser().parse_args(list(map(str, args))))


class TeacherTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        records = []
        for name, text, purpose in (
            ("a", "Indigo", "training"),
            ("b", "Violet", "training"),
            ("c", "Gold", "evaluation"),
            ("d", "Silver", "development"),
            ("e", "Orange", "search"),
        ):
            path = self.root / f"{name}.txt"
            data = text.encode("ascii")
            # Held-out and search-only sources should never be opened.
            if purpose == "training":
                path.write_bytes(data)
            records.append(
                {
                    "id": name,
                    "revision": name.upper(),
                    "family": name,
                    "uses": [purpose],
                    "path": path.name,
                    "sha256": sha256(data).hexdigest(),
                }
            )
        inventory = {"version": 1, "sources": records}
        self.inventory = self.root / "inventory.json"
        self.inventory.write_text(json.dumps(inventory))
        self.sources = parse_inventory(inventory)
        self.refs = [citation(source, "line:1") for source in self.sources]
        self.key = {
            "id": "colour",
            "question": "What colour in B?",
            "answer": "Violet",
            "citation": self.refs[1],
        }
        self.inputs = (self.root, self.sources, [self.key])
        self.names = ["recent", "early"]
        first, second = tasks(*self.inputs, self.names)
        self.right = dict(first, answer="Violet", citations=[self.refs[1]])
        self.old = dict(second, answer="Indigo", citations=[self.refs[0]])

    def test_cli_round_trip_and_fresh_output(self):
        questions = self.root / "training.json"
        questions.write_text(json.dumps([self.key]))
        args = [self.inventory, questions, "--teacher", "recent", "--teacher", "early"]
        plan = self.root / "tasks.json"
        self.assertEqual(command("teachers", *args, "--output", plan), {"tasks": 2})
        self.assertEqual(read_json(plan), tasks(*self.inputs, self.names))
        self.assertNotIn("Violet", plan.read_text())
        self.assertNotIn("citation", plan.read_text())
        with self.assertRaises(LibraryError):
            command("teachers", *args, "--output", plan)
        batch = self.root / "batch.json"
        batch.write_text(json.dumps([self.old, self.right]))
        accepted = command("teachers", *args, "--responses", batch)
        self.assertEqual(len(accepted["examples"]), 1)
        self.assertEqual(accepted["examples"][0]["citations"], [self.refs[1]])
        self.assertNotIn("pairs", accepted)
        report = command("preferences", *args, batch)
        self.assertEqual(report["counts"], accepted["counts"])
        [pair] = report["pairs"]
        self.assertEqual(pair["id"], self.key["id"])
        self.assertEqual(pair["chosen"]["teacher"], "recent")
        self.assertEqual(pair["rejected"]["teacher"], "early")
        self.assertEqual(pair["rejected"]["citations"], [self.refs[0]])

    def test_coordination_separates_errors_from_genuine_answers(self):
        observed = []

        def good(request):
            observed.append(request.copy())
            return dict(request, answer="Violet", citations=[self.refs[1]])

        def unavailable(request):
            raise OSError("Do not include this in output")

        def spoof(request):
            request["teacher"] = "other"
            return dict(request, answer="Indigo", citations=[self.refs[0]])

        models = {
            "recent": good,
            "also right": good,
            "unavailable": unavailable,
            "abstains": lambda task: dict(task, answer=None, citations=[]),
            "mislabelled": spoof,
            "malformed": lambda task: dict(task, answer=5, citations=[]),
            "failed": lambda task: dict(task, failure="failed"),
            "unsupported": lambda task: dict(task, answer="Blue", citations=[self.refs[1]]),
            "early": lambda task: dict(task, answer="Indigo", citations=[self.refs[0]]),
        }
        report = coordinate(*self.inputs, models)
        self.assertEqual(set(observed[0]), {"id", "teacher", "question", "task_sha256"})
        self.assertNotIn("Do not include", json.dumps(report))
        self.assertNotIn("Blue", json.dumps(report))
        self.assertEqual(
            report["counts"],
            {
                "accepted": 2,
                "rejected": 1,
                "unsupported": 1,
                "abstained": 1,
                "failed": 2,
                "invalid": 2,
            },
        )
        self.assertEqual(len(report["outcomes"]), len(models))
        self.assertEqual(len(report["examples"]), 1)
        self.assertEqual(len(report["pairs"]), 2)
        self.assertEqual({p["rejected"]["teacher"] for p in report["pairs"]}, {"early"})

    def test_complete_batch_and_study_binding(self):
        for batch in (
            [self.right],
            [self.right, self.right],
            [self.right, self.old, self.old],
            [self.right, dict(self.old, teacher="other")],
            [self.right, dict(self.old, id="unexpected")],
            [self.right, dict(self.old, question="Changed?")],
            [self.right, dict(self.old, task_sha256=self.right["task_sha256"])],
            [self.right, dict(self.old, unexpected=True)],
            [self.right, dict(self.old, failure="failed")],
            [self.right, dict(self.old, answer=None)],
            [self.right, dict(self.old, answer=True)],
        ):
            with self.assertRaises(LibraryError):
                assemble(*self.inputs, self.names, batch)
        for teachers in ([], ["x", "x"], [" x"], [False], "abc"):
            with self.assertRaises(LibraryError):
                tasks(*self.inputs, teachers)
        with self.assertRaises(LibraryError):
            assemble(*self.inputs, self.names, [self.right, self.old], seed="1")
        # Even an unrelated metadata change invalidates the task fingerprint.
        changed = (*self.sources[:-1], replace(self.sources[-1], title="Changed"))
        with self.assertRaises(LibraryError):
            assemble(self.root, changed, [self.key], self.names, [self.right, self.old])

    def test_validate_all_questions_before_first_adapter_call(self):
        called = []
        held_out = dict(self.key, id="another", citation=self.refs[2], answer="Gold")
        with patch("englib.library.read_pinned", wraps=read_pinned) as reader:
            with self.assertRaises(LibraryError):
                coordinate(self.root, self.sources, [self.key, held_out], {"x": called.append})
            self.assertEqual([call.args[1].id for call in reader.call_args_list], ["b"])
        self.assertFalse(called)

    def test_never_read_outside_training_or_export_unsupported_text(self):
        with patch("englib.library.read_pinned", wraps=read_pinned) as reader:
            for refs in ([], *([ref] for ref in self.refs[2:]), [dict(self.refs[0], revision="X")]):
                batch = [self.right, dict(self.old, citations=refs, answer="secret text")]
                report = assemble(*self.inputs, self.names, batch)
                self.assertEqual(report["pairs"], [])
                self.assertEqual(report["counts"]["unsupported"], 1)
                self.assertNotIn("secret text", json.dumps(report))
            self.assertEqual({call.args[1].id for call in reader.call_args_list}, {"b"})

    def test_no_pair_across_questions_and_no_fallback_for_no_match(self):
        other = dict(
            self.key,
            id="second",
            question="What colour in A?",
            answer="Indigo",
            citation=self.refs[0],
        )
        report = coordinate(
            self.root,
            self.sources,
            [self.key, other],
            {
                "one": lambda task: dict(task, answer="Violet", citations=[self.refs[1]]),
            },
        )
        self.assertEqual(report["counts"]["accepted"], 1)
        self.assertEqual(report["counts"]["rejected"], 1)
        self.assertEqual([row["id"] for row in report["examples"]], ["colour"])
        self.assertEqual(report["pairs"], [])

    def test_recheck_both_sides_against_current_bytes(self):
        for name in ("a", "b"):
            path = self.root / f"{name}.txt"
            previous = path.read_bytes()
            path.write_bytes(b"new content")
            with self.assertRaises(LibraryError):
                assemble(*self.inputs, self.names, [self.right, self.old])
            path.write_bytes(previous)

    def test_source_changes_during_adapter_call(self):
        def slow(request):
            (self.root / "b.txt").write_bytes(b"revised")
            return dict(request, answer="Violet", citations=[self.refs[1]])

        with self.assertRaises(LibraryError):
            coordinate(*self.inputs, {"slow": slow})
