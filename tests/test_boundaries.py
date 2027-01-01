"""Regression cases across the extraction, teaching and scoring interfaces."""

import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from englib import audit, evidence, publication, tuning
from englib.inventory import parse_json, read_json
from englib.library import citation, search
from englib.model import LibraryError, Source
from englib.quality import compare_readings, table
from tests.test_quality import ocr
from tests.test_workflow import DEMO, invoke


class Boundaries(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_inventoried_source_cannot_be_reused_as_question_file(self):
        inv = self.root / "inventory.json"
        data = read_json(DEMO / "inventory.json")
        (self.root / "manual-b.txt").write_bytes((DEMO / "manual-b.txt").read_bytes())
        secret = self.root / "source.json"
        secret.write_bytes((DEMO / "training.json").read_bytes())
        alias = self.root / "alias"
        alias.hardlink_to(secret)
        link = self.root / "link"
        link.symlink_to(secret)
        for use in ([], ["search"], ["evaluation"]):
            data["sources"][-1].update(path="source.json", uses=use)
            inv.write_text(json.dumps(data))
            for path in (secret, alias, link):
                with self.subTest(use=use, name=path.name):
                    with patch("englib.tuning.read_json", side_effect=AssertionError):
                        with self.assertRaises(LibraryError):
                            tuning.fine_tune(inv, path)
                    with patch("englib.cli.read_json", side_effect=AssertionError):
                        invoke("examples", inv, path, fails=True)
                    invoke("teachers", inv, path, "--teacher", "a", fails=True)

    def test_no_label_or_location_loss(self):
        for pair in (
            ("Chapter   1", "Chapter 1"),
            ("Café", "Cafe\u0301"),
            ("\u03b1\u0345\u0301", "\u03b1\u0301\u0345"),
        ):
            with self.assertRaises(LibraryError):
                publication._passages([{"public_label": t, "text": "excerpt"} for t in pair])
        data = b'"two\r\nlines"\n'
        (self.root / "a.csv").write_bytes(data)
        source = Source(
            "a", "r", "a", frozenset({"search"}), path="a.csv", sha256=sha256(data).hexdigest()
        )
        hits = search(self.root, [source], "two")
        review = evidence.assess(
            self.root, (source,), [{"claim": "two\r\nlines", "evidence": hits}]
        )
        self.assertTrue(review["claims"][0]["exact_passage"])

    def test_flags_cannot_disappear(self):
        for word_flags, page_flags in ((True, False), (False, False), (False, True)):
            first = ocr()
            if not word_flags:
                first["words"][1]["flags"] = []
            if not page_flags:
                first["flags"] = []
            with self.assertRaises(LibraryError):
                compare_readings(first, {"text": first["text"]})
            with self.assertRaises(LibraryError):
                table(first)
        for delim in ("\r", "\r\n", "\n", "\u2028"):
            a, b = ({"text": "abc" + delim + word} for word in ("123", "124"))
            result = compare_readings(a, b)["differences"][0]["first"]
            self.assertEqual((result["line"], result["column"]), (2, 1))

    def test_symbol_only_answer_overlap(self):
        groups = {}
        records = []
        for group, question in (("evaluation", "Which mark?"), ("training", "Read ±")):
            data = ("±\n" + group).encode()
            name = group + ".txt"
            (self.root / name).write_bytes(data)
            s = Source(
                group, "1", group, frozenset({group}), path=name, sha256=sha256(data).hexdigest()
            )
            records.append(s)
            groups[group] = [
                {
                    "id": group,
                    "citation": citation(s, "line:1"),
                    "question": question,
                    "answer": "±",
                }
            ]
        result = audit.audit(self.root, tuple(records), groups)
        self.assertTrue(result["requires_review"])
        self.assertEqual(result["pairs"][0]["counts"], {"answer": 1, "answer_in_prompt": 1})

    def test_lost_decimal_precision_would_change_a_decision(self):
        for literal in (
            b"1e-400",
            b"50.5000000000000001",
            b"1e400",
            b"80.000000000000001",
            b"1e23",
            b"-1e23",
        ):
            with self.subTest(literal=literal), self.assertRaises(LibraryError):
                parse_json(literal)
        self.assertEqual(parse_json(b"50.500"), 50.5)
        self.assertEqual(parse_json(b"1e20"), 10**20)
        self.assertEqual(parse_json(b"100000000000000000000000"), 10**23)
        task = self.root / "task"
        task.write_text('{"force_N":1e-400,"stiffness_N_per_mm":1,"limit_mm":0}')
        actions = self.root / "actions"
        actions.write_text(
            json.dumps(
                [
                    {"op": "set_spring", "stiffness_N_per_mm": 1},
                    {"op": "apply", "force_N": 0},
                    {"op": "solve"},
                    {"op": "report", "displacement_mm": 0},
                ]
            )
        )
        invoke("operator-run", task, actions, fails=True)

    def test_collapsed_questions_cannot_teach_conflicting_answers(self):
        model = SimpleNamespace(
            config=SimpleNamespace(eos_token_id=99, vocab_size=100, max_position_embeddings=100)
        )
        tok = SimpleNamespace(
            encode=lambda text, **kw: SimpleNamespace(ids=[{"x": 1, "y": 2}.get(text, 0)]),
            decode=lambda ids, **kw: {1: "x", 2: "y"}[ids[0]],
        )
        rows = [{"question": "Rev A", "answer": "x"}, {"question": "Rev B", "answer": "y"}]
        with self.assertRaisesRegex(LibraryError, "conflicting"):
            tuning._fit(None, model, None, tok, rows, {"max_length": 100})
