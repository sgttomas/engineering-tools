"""End-to-end generation checks with invented files only."""

import json
import unittest
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib import dataset, generation, inventory, library
from englib.model import LibraryError
from tests.test_workflow import invoke


class GenerationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "inventory.json"
        self.out = self.root / "out"
        self.reviews = self.root / "reviews.json"

    def write_inventory(self, rows):
        self.path.write_text(json.dumps({"version": 1, "sources": rows}))

    def record(self, name, data=b"Line", uses=("training",)):
        (self.root / name).write_bytes(data)
        return {
            "id": name,
            "revision": "A",
            "family": name,
            "path": name,
            "uses": list(uses),
            "sha256": sha256(data).hexdigest(),
        }

    def test_synthetic_replay_and_isolation(self):
        summary = invoke("synthetic", self.out, "--count", 2, "--seed", "fixture")
        self.assertEqual(summary, {"sources": 6, "evaluation_questions": 4})
        other = self.root / "other"
        generation.synthetic(other, seed="fixture", count=2)
        for file in self.out.rglob("*"):
            if file.is_file():
                copy = other / file.relative_to(self.out)
                self.assertEqual(file.read_bytes(), copy.read_bytes())
        third = self.root / "third"
        generation.synthetic(third, seed="different", count=2)
        path = self.out / "inventory.json"
        sources = library.load(path)
        self.assertNotEqual(sources, library.load(third / "inventory.json"))
        candidate = self.out / "candidate"
        self.assertEqual(list(candidate.iterdir()), [candidate / "questions.json"])
        prompts = inventory.read_json(self.out / "candidate/questions.json")
        keys = inventory.read_json(self.out / "private/evaluation.json")
        self.assertEqual(prompts, [{"id": k["id"], "question": k["question"]} for k in keys])
        for k in keys:
            self.assertNotIn(k["answer"], json.dumps(prompts))
            self.assertIn(
                {"text": k["answer"], "citation": k["citation"]},
                library.search(self.out, sources, k["answer"]),
            )
        answers = [
            {"id": k["id"], "answer": k["answer"], "citations": [k["citation"]]} for k in keys
        ]
        result = dataset.evaluate(self.out, sources, keys, answers, seed="fixture")
        self.assertEqual(result["passed"], 4)
        training = invoke("questions", path, "--seed", "fixture")
        self.assertTrue(training)
        held = {k["citation"]["source"] for k in keys}
        self.assertTrue(held.isdisjoint(q["citation"]["source"] for q in training))
        with self.assertRaises(LibraryError):
            dataset.examples(self.out, sources, keys, seed="fixture")

    def test_invalid_count_no_overwrite(self):
        for count in (True, 0, -1, 1.25, float("nan")):
            with self.assertRaises(LibraryError):
                generation.synthetic(self.out, count=count)
        self.out.mkdir()
        with self.assertRaises(LibraryError):
            generation.synthetic(self.out)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_questions_grounded_and_only_read_training(self):
        note = self.record("note.txt", b"Panel label is Green.  \n\nExhibit B\n")
        table = self.record("run.csv", b'Run,Color\nOne,"Light\r\nblue"\n')
        held = self.record("hold.txt", b"Private", ("search", "evaluation"))
        (self.root / "hold.txt").unlink()
        self.write_inventory([held, table, note])
        rows = generation.questions(self.path)
        self.assertEqual(len(rows), 6)
        self.write_inventory([note, held, table])
        self.assertEqual(rows, generation.questions(self.path))
        checked = dataset.examples(self.root, library.load(self.path), rows)
        self.assertEqual(len(checked), 6)
        by_answer = {q["answer"]: q["question"] for q in rows}
        self.assertIn("Panel label", by_answer["Panel label is Green.  "])
        self.assertIn("line:3", by_answer["Exhibit B"])
        self.assertIn("Color", by_answer["Light\r\nblue"])
        self.assertIn("One", by_answer["Light\r\nblue"])
        self.assertNotIn("Private", json.dumps(rows))
        (self.root / "note.txt").write_bytes(b"changed")
        with self.assertRaises(LibraryError):
            generation.questions(self.path)
        self.write_inventory([held])
        with self.assertRaises(LibraryError):
            generation.questions(self.path)

    def review(self, source):
        return {
            "id": "example-1",
            "citation": {
                "source": source["id"],
                "revision": "A",
                "location": "page:1",
                "sha256": source["sha256"],
            },
            "transcript": "Demo\n",
            "transcriber": "T1",
            "review": {
                "reviewer": "R1",
                "approved": True,
                "image_sha256": source["sha256"],
                "transcript_sha256": sha256(b"Demo\n").hexdigest(),
            },
        }

    def export(self, *rows):
        self.reviews.write_text(json.dumps(rows))
        return generation.vision_examples(self.path, self.reviews, self.out)

    def test_reject_ambiguous_or_unapproved_transcripts_before_image_read(self):
        source = self.record("page.png")
        self.write_inventory([source])
        good = self.review(source)
        changes = [
            {"transcript": "Demo"},
            {"extra": False},
            {"id": None},
            {"review": good["review"] | {"image_sha256": "0" * 64}},
            {"review": good["review"] | {"approved": 1}},
            {"review": good["review"] | {"reviewer": "t1"}},
            {"review": good["review"] | {"approved": False}},
            {"citation": good["citation"] | {"location": "page:2"}},
            {"citation": good["citation"] | {"revision": "B"}},
            {"citation": good["citation"] | {"sha256": "0" * 64}},
        ]
        with patch("englib.inventory.read_pinned", side_effect=AssertionError):
            for change in changes:
                with self.subTest(change=change), self.assertRaises(LibraryError):
                    self.export(good | change)
            with self.assertRaises(LibraryError):
                self.export(good, good | {"id": "second"})
        self.assertFalse(self.out.exists())

    def test_holdouts_and_image_overlap_refused_before_file_read(self):
        train = self.record("a.png")
        held = self.record("b.jpg", uses=("evaluation",))
        with patch("englib.inventory.read_pinned", side_effect=AssertionError):
            for records, requested in (([held], held), ([train, held], train)):
                self.write_inventory(records)
                with self.assertRaises(LibraryError):
                    self.export(self.review(requested))
            del train["sha256"]
            self.write_inventory([train])
            with self.assertRaises(LibraryError):
                self.export(self.review(held))
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(find_spec("PIL"), "requires Pillow")
    def test_vision_exact_copy_and_atomic_refusals(self):
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (100, 40), "white")
        ImageDraw.Draw(image).text((5, 5), "Demo", fill="black")
        image.save(self.root / "page.png")
        data = (self.root / "page.png").read_bytes()
        page = self.record("page.png", data)
        broken = self.record("bad.jpg", b"invalid bytes")
        self.write_inventory([page, broken])
        row = self.review(page)
        self.reviews.write_text(json.dumps([row, self.review(broken) | {"id": "second"}]))
        error = invoke("vision-examples", self.path, self.reviews, self.out, fails=True)
        self.assertNotIn("bad.jpg", error)
        self.assertNotIn("Demo", error)
        self.assertFalse(self.out.exists())
        self.reviews.write_text(json.dumps([row]))
        summary = invoke("vision-examples", self.path, self.reviews, self.out)
        self.assertEqual(summary, {"examples": 1})
        (example,) = inventory.read_json(self.out / "examples.json")
        self.assertEqual(example["answer"], "Demo\n")
        self.assertEqual(example["citations"], [row["citation"]])
        self.assertEqual((self.out / example["image"]).read_bytes(), data)
        with self.assertRaises(LibraryError):
            self.export(row)
        (self.root / "page.png").write_bytes(b"changed")
        self.out = self.root / "stale"
        with self.assertRaises(LibraryError):
            self.export(row)
        self.assertFalse(self.out.exists())
