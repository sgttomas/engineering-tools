"""Invented, local application demonstrations and rejected near misses."""

import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib.corpus import build
from englib.inventory import read_json
from englib.model import LibraryError
from englib.operator import SpringAdapter, run_episode
from tests.test_workflow import invoke


class CorpusTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.inventory = self.root / "inventory.json"
        self.output = self.root / "out.json"
        self.sources = {
            "trial": {
                "id": "trial",
                "revision": "1",
                "family": "test",
                "uses": ["evaluation"],
                "path": "unavailable.json",
                "sha256": "0" * 64,
            }
        }
        lines = ["Set the spring.", "Apply the force.", "Solve.", "Report displacement."]
        self.pin("manual", "\n".join(lines), suffix=".txt")
        self.ops = []
        for number, (op, field) in enumerate(
            (
                ("set_spring", "stiffness_N_per_mm"),
                ("apply", "force_N"),
                ("solve", None),
                ("report", "displacement_mm"),
            ),
            start=1,
        ):
            ref = {
                "source": "manual",
                "revision": "1",
                "location": f"line:{number}",
                "sha256": self.sources["manual"]["sha256"],
            }
            self.ops.append(
                {
                    "op": op,
                    "parameters": {field: "number"} if field else {},
                    "citation": ref,
                    "text": lines[number - 1],
                }
            )
        self.app = {"application": "test-spring", "version": "A"}
        self.pin("actions", self.app | {"operations": self.ops})
        task = {"force_N": 9, "stiffness_N_per_mm": 3, "limit_mm": 10}
        actions = [
            {"op": "set_spring", "stiffness_N_per_mm": 3},
            {"op": "apply", "force_N": 9},
            {"op": "solve"},
            {"op": "report", "displacement_mm": 3},
        ]
        self.trace = run_episode(SpringAdapter(), task, actions)
        self.demo = {"id": "local", "task": task, "episode": self.trace, "verified": True}
        self.pin("demonstrations", self.app | {"examples": [self.demo]})

    def pin(self, key, content, suffix=".json"):
        path = self.root / (key + suffix)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        self.sources[key] = {
            "id": key,
            "revision": "1",
            "family": key,
            "uses": ["training"],
            "sha256": sha256(path.read_bytes()).hexdigest(),
            "path": path.name,
        }
        self.save()

    def save(self):
        data = {"version": 1, "sources": list(self.sources.values())}
        self.inventory.write_text(json.dumps(data))

    def command(self, *, fails=False):
        return invoke(
            "corpus",
            self.inventory,
            self.output,
            "--manual",
            "manual",
            "--operations",
            "actions",
            "--interactions",
            "demonstrations",
            fails=fails,
        )

    def build(self):
        return build(
            self.inventory, manuals=["manual"], operations="actions", interactions="demonstrations"
        )

    def test_next_action_has_prior_history_only_and_three_locators(self):
        self.assertEqual(self.command(), {"passages": 4, "operations": 4, "examples": 4})
        corpus = read_json(self.output)
        self.assertEqual(self.build(), corpus)
        self.assertNotIn("trial", json.dumps(corpus))
        self.assertEqual(corpus["permissions"]["manual"], ["training"])
        steps = self.trace["steps"]
        for i, row in enumerate(corpus["examples"]):
            self.assertEqual(
                row["input"],
                {
                    "initial": self.trace["initial"],
                    "history": steps[:i],
                },
            )
            self.assertEqual(row["target"], steps[i]["action"])
            demo, op, manual = row["citations"]
            self.assertEqual(demo["location"], f"/examples/0/episode/steps/{i}")
            self.assertEqual(op["location"], f"/operations/{i}")
            self.assertEqual(manual, corpus["passages"][i]["citation"])
            for ref in row["citations"]:
                self.assertEqual(ref["sha256"], self.sources[ref["source"]]["sha256"])
        self.command(fails=True)
        self.assertEqual(read_json(self.output), corpus)

    def test_require_explicit_distinct_manual_selection(self):
        self.pin("appendix", "Extra line.", suffix=".txt")
        self.assertEqual(len(self.build()["passages"]), 4)
        ids = {"operations": "actions", "interactions": "demonstrations"}
        data = build(self.inventory, manuals=["manual", "appendix"], **ids)
        self.assertEqual(data["passages"][-1]["citation"]["source"], "appendix")
        for manuals in ([], ["unknown"], ["appendix"], ["manual", "manual"], ["actions"]):
            with self.subTest(manuals=manuals), self.assertRaises(LibraryError):
                build(self.inventory, manuals=manuals, **ids)

    def test_check_entire_assignment_before_any_file_read(self):
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            for key in ("actions", "manual", "demonstrations"):
                original = self.sources[key]
                for uses in (
                    [],
                    ["search"],
                    ["development"],
                    ["evaluation"],
                    ["training", "evaluation"],
                ):
                    self.sources[key] = original | {"uses": uses, "related": ["trial"]}
                    self.save()
                    with self.subTest(key=key, uses=uses), self.assertRaises(LibraryError):
                        self.build()
                self.sources[key] = original.copy()
                del self.sources[key]["sha256"]
                self.save()
                with self.assertRaises(LibraryError):
                    self.build()
                self.sources[key] = original
            self.sources["trial"]["sha256"] = self.sources["actions"]["sha256"]
            self.save()
            with self.assertRaises(LibraryError):
                self.build()

    def test_reject_changed_bytes_in_every_input(self):
        for key in ("actions", "manual", "demonstrations"):
            path = self.root / self.sources[key]["path"]
            good = path.read_bytes()
            path.write_bytes(good + b" ")
            with self.subTest(key=key), self.assertRaises(LibraryError):
                self.build()
            path.write_bytes(good)

    def test_exact_manual_evidence_and_operation_schema(self):
        row = self.ops[0]
        for change in (
            {"text": row["text"] + " "},
            {"parameters": {"op": "string"}},
            {"parameters": {"x": "unknown"}},
            {"extra": True},
            *(
                {"citation": row["citation"] | delta}
                for delta in (
                    {"source": "trial"},
                    {"revision": "2"},
                    {"location": "line:2"},
                    {"sha256": "0" * 64},
                )
            ),
        ):
            self.pin("actions", self.app | {"operations": [row | change, *self.ops[1:]]})
            with self.subTest(change=change), self.assertRaises(LibraryError):
                self.build()
        self.pin("actions", self.app | {"operations": [*self.ops, row]})
        with self.assertRaises(LibraryError):
            self.build()

    def test_reject_unsupported_action_even_at_last_step_without_partial_output(self):
        for action in (
            {"op": "sensitive_command"},
            {"op": "report"},
            {"op": "report", "displacement_mm": True},
            {"op": "report", "displacement_mm": 3, "extra": "argument"},
        ):
            self.trace["steps"][-1]["action"] = action
            self.pin("demonstrations", self.app | {"examples": [self.demo]})
            error = self.command(fails=True)
            self.assertNotIn("sensitive_command", error)
            self.assertNotIn(str(self.root), error)
            self.assertFalse(self.output.exists())

    def test_only_verified_complete_training_demonstrations(self):
        for change in (
            {"verified": 1},
            {"verified": False},
            {"expected": {}},
            {"episode": self.trace | {"status": "failed"}},
            {"episode": self.trace | {"unused_actions": 1}},
            {"task": {"nested": [{"expected": {"actions": []}}]}},
            {"episode": self.trace | {"initial": {"answer_key": "hidden"}}},
        ):
            self.pin("demonstrations", self.app | {"examples": [self.demo | change]})
            with self.subTest(change=change), self.assertRaises(LibraryError):
                self.build()
        data = self.app | {"examples": [self.demo]}
        for invalid in (
            data | {"version": "B"},
            data | {"examples": [self.demo, self.demo]},
            [{"id": "trial", "task": {}, "expected": {}}],
            json.dumps(data).replace('"verified": true', '"verified": false, "verified": true'),
            json.dumps(data).replace('"force_N": 9', '"force_N": 1e999'),
        ):
            self.pin("demonstrations", invalid)
            with self.assertRaises(LibraryError):
                self.build()
