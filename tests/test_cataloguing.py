"""Synthetic checks of source permissions, revision claims and exact replay."""

import argparse
import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib.cataloguing import classify, coverage, register, revisions
from englib.library import load, search
from englib.model import LibraryError, Source

DEMO = Path(__file__).resolve().parents[1] / "examples"
SOURCES = load(DEMO / "inventory.json")
RULES = {
    "document_type": {"guide": ["Manual"]},
    "discipline": {"safety": ["safeguard"]},
    "topic": {"label": ["PANEL label"], "colour": ["violet"]},
}


class CatalogueTests(unittest.TestCase):
    def test_commands(self):
        parser = argparse.ArgumentParser()
        register(parser.add_subparsers(dest="command", required=True))

        def run(command, *options):
            args = parser.parse_args([command, str(DEMO / "inventory.json"), *options])
            return args.handler(args)

        with TemporaryDirectory() as folder:
            file = Path(folder) / "input.json"
            file.write_text(json.dumps(RULES))
            first, second = run("classify", str(file))
            self.assertEqual(first["unknown"], ["discipline"])
            self.assertEqual([m["label"] for m in first["matches"]], ["guide", "label"])
            match = second["matches"][-1]
            self.assertEqual(match["term"], "violet")
            hits = search(DEMO, SOURCES, "panel label")
            self.assertEqual(match["citation"], hits[1]["citation"])
            file.write_text(json.dumps({"manual-2": ["manual-1"]}))
            editions = run("revisions", "--supersedes", str(file))["families"]["manual"]
            self.assertEqual(editions[0]["superseded_by"], ["manual-2"])
            hits_file = Path(folder) / "hits.json"
            hits_file.write_text(json.dumps(hits))
            file.write_text(json.dumps({"manual-1": ["line:2"], "manual-2": ["line:2"]}))
            result = run("coverage", "--locations", str(file), "--hits", str(hits_file))
            self.assertEqual(result["scope"], "declared")
            self.assertEqual(result["locations"]["verified"], 2)
            self.assertEqual(run("coverage")["locations"]["unverified"], 4)
            file.write_text("null")
            with self.assertRaises(LibraryError):
                run("coverage", "--hits", str(file))

    def test_permissions(self):
        excluded = SOURCES[2:]
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            self.assertEqual(classify(DEMO, excluded, RULES), [])
            self.assertEqual(revisions(DEMO, excluded), {"families": {}, "exact_duplicates": []})
            counts = coverage(DEMO, excluded)
            self.assertEqual(counts["sources"]["excluded"], 2)
            for source in excluded:
                self.assertNotIn(source.id, json.dumps(counts))
                with self.assertRaises(LibraryError):
                    coverage(DEMO, excluded, locations={source.id: ["cell:B1"]})

    def test_ambiguous_source_or_location_is_rejected(self):
        with self.assertRaises(LibraryError):
            coverage(DEMO, [SOURCES[0], replace(SOURCES[0], uses=frozenset())])
        with self.assertRaises(LibraryError):
            coverage(DEMO, SOURCES, locations={"manual-1": ["line:1", "line:1"]})

    def test_rule_validation_and_unknowns(self):
        rules = {"topic": {"manual": ["panel"], "electrical": ["PANEL"]}}
        row = classify(DEMO, SOURCES, rules)[0]
        self.assertEqual(row["unknown"], ["document_type", "discipline"])
        self.assertEqual(len(row["matches"]), 2)
        for invalid in (
            {},
            {"title": {}},
            {"topic": {}},
            {"topic": {"a": "term"}},
            {"topic": {"a": []}},
            {"topic": {"a": [False]}},
            {"topic": {"a": ["term", "TERM"]}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(LibraryError):
                classify(DEMO, SOURCES, invalid)

    def test_no_inferred_order_or_unchecked_copies(self):
        a, b = SOURCES[:2]
        records = [
            replace(a, revision="2099-01-01"),
            replace(b, revision="2000-01-01"),
            replace(a, id="uncertain", path=None),
        ]
        report = revisions(DEMO, records)
        self.assertEqual(report["exact_duplicates"], [])
        editions = report["families"]["manual"]
        self.assertTrue(all(not e["superseded_by"] for e in editions))
        self.assertFalse(editions[-1]["bytes_checked"])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (a.path, b.path):
                (root / name).write_bytes((DEMO / a.path).read_bytes())
            copy = replace(b, family="other", sha256=a.sha256)
            report = revisions(root, [a, copy])
            self.assertEqual(report["exact_duplicates"], [[a.id, b.id]])
            (root / b.path).write_text("changed")
            with self.assertRaises(LibraryError):
                revisions(root, [a, copy])

    def test_invalid_successions(self):
        a, b = SOURCES[:2]
        sources = [*SOURCES, replace(a, id="other", family="different", path=None)]
        for links in (
            {a.id: [a.id]},
            {a.id: [b.id], b.id: [a.id]},
            {a.id: ["other"]},
            {a.id: ["note-1"]},
            {"unknown": [a.id]},
            {a.id: [b.id, b.id]},
        ):
            with self.subTest(links=links), self.assertRaises(LibraryError):
                revisions(DEMO, sources, links)

    def test_gaps_and_changed_pins(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for key, text in (("stale", "changed"), ("blank", " "), ("read", "x\ny")):
                (root / f"{key}.txt").write_text(text)
            sources = [
                Source(
                    key,
                    "1",
                    "family",
                    frozenset({"search"}),
                    path=f"{key}.txt",
                    sha256=sha256(text.encode()).hexdigest(),
                )
                for key, text in (("gone", ""), ("stale", "old"), ("blank", " "), ("read", "x\ny"))
            ]
            unpinned = replace(sources[0], id="later", path="later.txt", sha256=None)
            records = [*sources, unpinned, *SOURCES[2:]]
            locations = {s.id: ["line:1"] for s in records if "search" in s.uses}
            locations["read"].extend(["line:2", "line:3"])
            hits = search(root, [sources[-1]], "y")
            result = coverage(root, records, locations=locations, hits=hits)
            self.assertEqual(
                result["sources"],
                {
                    "total": 7,
                    "excluded": 2,
                    "stale": 1,
                    "missing": 1,
                    "unpinned": 1,
                    "unreadable": 1,
                    "readable": 1,
                },
            )
            self.assertEqual(
                result["locations"],
                {
                    "total": 7,
                    "missing": 2,
                    "stale": 1,
                    "unpinned": 1,
                    "unreadable": 1,
                    "readable": 2,
                    "verified": 1,
                    "unverified": 1,
                },
            )
            (root / "read.txt").write_text("y")
            result = coverage(root, records, hits=hits)
            self.assertEqual(result["sources"]["stale"], 2)
            self.assertEqual(result["unmatched_hits"], 1)
            self.assertEqual(result["locations"]["verified"], 0)
            for source in (sources[-1], unpinned):
                with self.assertRaises(LibraryError):
                    classify(root, [source], RULES)

    def test_hit_validation(self):
        hit = search(DEMO, SOURCES, "Indigo")[0]
        ref = hit["citation"]
        for change in (
            {"text": "Indigo"},
            {"citation": ref | {"sha256": "0" * 64}},
            {"citation": ref | {"location": "line:1"}},
            {"citation": ref | {"revision": "B"}},
        ):
            result = coverage(DEMO, SOURCES, hits=[hit | change])
            self.assertEqual(result["locations"]["verified"], 0)
            self.assertEqual(result["unmatched_hits"], 1)
        for invalid in (
            [hit, hit],
            [hit | {"extra": "private"}],
            [hit | {"text": False}],
            [hit | {"citation": ref | {"source": "test-sheet-1"}}],
            [hit | {"citation": ref | {"location": None}}],
            [hit | {"citation": ref | {"sha256": "abc"}}],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(LibraryError):
                coverage(DEMO, SOURCES, hits=invalid)
        with self.assertRaises(LibraryError):
            coverage(DEMO, SOURCES, hits=[hit], locations={"manual-1": ["line:1"]})
