"""Use only the invented manuals and temporary offline studies."""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib import library
from englib.generation import synthetic
from englib.inventory import read_json
from englib.model import LibraryError, Source
from englib.retrieval import benchmark, related, section, semantic
from tests.test_workflow import DEMO, invoke


class ConceptSearchTests(unittest.TestCase):
    def setUp(self):
        self.sources = library.load(DEMO / "inventory.json")

    def test_alias_reaches_exact_evidence_and_breaks_ties_by_id(self):
        hits = semantic(DEMO, reversed(self.sources), "TAG")
        self.assertEqual([hit["citation"]["revision"] for hit in hits], ["A", "B"])
        self.assertEqual(hits[0]["matched_terms"], ["label"])
        self.assertEqual(hits[0]["score"], hits[1]["score"])
        self.assertGreater(hits[0]["score"], 0)
        evidence = library.Evidence(DEMO, self.sources)
        for hit in hits:
            evidence.check(hit["citation"], hit["text"])
        self.assertEqual(semantic(DEMO, self.sources, "tag", concepts={}), [])
        self.assertEqual(semantic(DEMO, self.sources, "tag", limit=1), hits[:1])
        ranked = invoke("semantic", DEMO / "inventory.json", "Violet TAG")
        self.assertGreater(ranked[0]["score"], ranked[1]["score"])
        self.assertEqual(ranked[0]["text"], "The panel label is Violet.")

    def test_longest_alias_and_unicode_normalization(self):
        concepts = {"panel label": ["screen tag", "Étiquette"], "panel": ["screen"]}
        for query in ("SCREEN-TAG", "E\u0301tiquette"):
            hits = semantic(DEMO, self.sources, query, concepts=concepts)
            self.assertEqual(len(hits), 2)
            self.assertEqual(hits[0]["matched_terms"], ["panel label"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "concepts.json"
            path.write_text(json.dumps(concepts))
            self.assertEqual(
                invoke("semantic", DEMO / "inventory.json", "screen tag", "--concepts", path),
                hits,
            )
            for bad in ('{"x":["y"],"x":["z"]}', "null"):
                path.write_text(bad)
                invoke("semantic", DEMO / "inventory.json", "x", "--concepts", path, fails=True)

    def test_validation_before_read(self):
        with patch("englib.library._passages", side_effect=AssertionError):
            for bad in (
                [],
                {"tag": "label"},
                {"x": []},
                {"x": [1]},
                {"!": ["y"]},
                {"x": ["x"]},
                {"X": ["y-z"], "y z": ["other"]},
            ):
                with self.subTest(bad=bad), self.assertRaises(LibraryError):
                    semantic(DEMO, self.sources, "tag", concepts=bad)
            for bad in ("  ", "???", 1, False):
                with self.assertRaises(LibraryError):
                    semantic(DEMO, self.sources, bad)
            for bad in (-1, 0, True, 1.5, float("inf")):
                with self.assertRaises(LibraryError):
                    semantic(DEMO, self.sources, "tag", limit=bad)
                with self.assertRaises(LibraryError):
                    related(self.sources, "manual-1", depth=bad)

    def test_excluded_and_changed_bytes(self):
        with patch("englib.library._passages", side_effect=AssertionError):
            self.assertEqual(semantic(DEMO, self.sources[2:], "Amber"), [])
            with self.assertRaises(LibraryError):
                section(DEMO, self.sources, "test-sheet-1", "cell:B2")
        for digest in (None, "0" * 64):
            changed = [replace(self.sources[0], sha256=digest)]
            with self.assertRaises(LibraryError):
                semantic(DEMO, changed, "tag")
            with self.assertRaises(LibraryError):
                section(DEMO, changed, "manual-1", "line:2")


class GraphTests(unittest.TestCase):
    def test_shortest_paths_cycles_and_excluded_bridges(self):
        search = frozenset({"search"})
        sources = (
            Source("a", "1", "guide", search, ("secret",), path="private.txt"),
            Source("b", "2", "guide", search),
            Source("c", "1", "catalogue", search, ("b",), sha256="a" * 64),
            Source("d", "1", "other", search, ("c",), sha256="a" * 64),
            Source("secret", "1", "hidden", frozenset({"training"}), ("far",)),
            Source("far", "1", "distant", search),
        )
        with patch("englib.library._passages", side_effect=AssertionError):
            direct = related(sources, "a")
            self.assertEqual(direct["edges"], [{"from": "a", "to": "b", "kind": "family"}])
            graph = related(iter(sources), "a", depth=10)
        self.assertEqual(
            [(node["source"], node["distance"]) for node in graph["nodes"]],
            [("a", 0), ("b", 1), ("c", 2), ("d", 3)],
        )
        self.assertEqual(
            [edge["kind"] for edge in graph["edges"]],
            ["family", "related", "related", "same_bytes"],
        )
        self.assertEqual(graph, related(reversed(sources), "a", depth=3))
        for marker in ("secret", "private", "far", "hidden"):
            self.assertNotIn(marker, json.dumps(graph))
        for key in ("secret", "absent"):
            with self.assertRaises(LibraryError) as failure:
                related(sources, key)
            self.assertNotIn(key, str(failure.exception))

    def test_cited_context_uses_exact_location(self):
        args = ("related", DEMO / "inventory.json", "manual-2")
        hit = invoke(*args, "--location", "line:2", "--radius", "0")
        self.assertEqual(len(hit["passages"]), 1)
        self.assertEqual(hit["passages"][0]["text"], "The panel label is Violet.")
        nearby = invoke(*args, "--location", "line:2")["passages"]
        self.assertEqual([p["citation"]["location"] for p in nearby], ["line:1", "line:2"])
        self.assertEqual(library.verify(DEMO, library.load(args[1]), nearby), {"matched": 2})
        invoke(*args, "--radius", "1", fails=True)
        invoke(*args, "--location", "Line:2", fails=True)
        invoke(*args, "--location", "line:2", "--radius", "-1", fails=True)


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "study"
        synthetic(self.root, count=2)
        self.inventory = self.root / "inventory.json"
        self.keys = self.root / "private/evaluation.json"
        self.rows = read_json(self.keys)
        self.sources = library.load(self.inventory)

    def test_hit_and_reciprocal_rank_over_identical_queries(self):
        report = invoke("benchmark", self.inventory, self.keys, "--k", "1")
        zero = {"hits": 0, "hit_at_k": 0.0, "mrr_at_k": 0.0}
        self.assertEqual(
            report,
            {
                "queries": 4,
                "k": 1,
                "modes": {
                    "literal": zero,
                    "lexical": {"hits": 2, "hit_at_k": 0.5, "mrr_at_k": 0.5},
                    "semantic": {"hits": 4, "hit_at_k": 1.0, "mrr_at_k": 1.0},
                },
            },
        )
        ranked = benchmark(self.root, iter(self.sources), self.rows, k=2, concepts={})["modes"]
        self.assertEqual(ranked["lexical"], {"hits": 4, "hit_at_k": 1.0, "mrr_at_k": 0.75})
        self.assertEqual(ranked["semantic"], ranked["lexical"])
        missed = [row | {"question": "nonexistent"} for row in self.rows]
        result = benchmark(self.root, self.sources, missed)
        self.assertEqual(result["modes"], dict.fromkeys(ranked, zero))

    def test_only_the_exact_revision_counts(self):
        revisions = [
            replace(s, uses=frozenset({"search", "evaluation"}))
            for s in library.load(DEMO / "inventory.json")[:2]
        ]
        key = read_json(DEMO / "training.json")[0] | {"question": "panel label"}
        first = benchmark(DEMO, revisions, [key], k=1)
        both = benchmark(DEMO, revisions, [key], k=2)
        for mode in ("literal", "lexical", "semantic"):
            self.assertEqual(first["modes"][mode]["hits"], 0)
            self.assertEqual(both["modes"][mode]["mrr_at_k"], 0.5)

    def test_wrong_location_answer_empty_key_and_duplicates(self):
        key = self.rows[0]
        wrong = key | {"citation": key["citation"] | {"location": "line:2"}}
        for bad in (
            [],
            [wrong],
            [key | {"answer": "wrong"}],
            [key, key],
            [key | {"extra": 1}],
            [key | {"citation": {}}],
            [False],
        ):
            with self.assertRaises(LibraryError):
                benchmark(self.root, self.sources, bad)
        with self.assertRaises(LibraryError):
            benchmark(self.root, self.sources, self.rows, k=True)
        prompts = self.root / "candidate/questions.json"
        err = invoke("benchmark", self.inventory, prompts, fails=True)
        for value in (str(self.root), key["id"], key["question"], key["answer"]):
            self.assertNotIn(value, err)

    def test_preflight_denies_wrong_permissions_and_partition_before_read(self):
        with patch("englib.library._passages", side_effect=AssertionError):
            for file in ("training.json", "evaluation.json"):
                with self.assertRaises(LibraryError):
                    benchmark(DEMO, library.load(DEMO / "inventory.json"), read_json(DEMO / file))

    def test_reads_only_evaluation_sources_and_checks_uncited_distractors(self):
        for source in self.sources:
            if "training" in source.uses:
                (self.root / source.path).write_bytes(b"changed training source")
        self.assertEqual(benchmark(self.root, self.sources, self.rows)["queries"], 4)
        (self.root / self.sources[-1].path).write_bytes(b"changed evaluation source")
        with self.assertRaises(LibraryError):
            benchmark(self.root, self.sources, self.rows[:1])
