"""Synthetic OCR, reading comparisons and independent finite-population checks."""

import argparse
import json
import unittest
from copy import deepcopy
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.model import LibraryError
from englib.quality import compare_readings, quality, register, table


def word(text="Ink", x=0, y=0, **other):
    return {"left": x, "top": y, "width": 8, "height": 5, "text": text, "confidence": 93} | other


def ocr():
    return {
        "citation": {
            "source": "invented",
            "revision": "A",
            "location": "page:1",
            "sha256": "d" * 64,
        },
        "width": 100,
        "height": 50,
        "text": "Ink\n-0.20",
        "flags": ["low_confidence", "number_or_symbol"],
        "words": [
            word(line=1, order=1, flags=[]),
            word(
                "-0.20",
                5,
                20,
                line=2,
                order=2,
                confidence=64.5,
                flags=["low_confidence", "number_or_symbol"],
            ),
        ],
    }


def cell(text, column):
    return {"row": 1, "column": column, "text": text}


class LayoutTests(unittest.TestCase):
    def test_infer_columns_and_rows_without_filling_blank_cells(self):
        reading = {"words": [word("0,70", 24, 10, confidence=66), word("Name"), word("Qty", 22)]}
        result = table(reading)
        self.assertEqual(result["reading"], reading)
        self.assertEqual(result["unplaced"], [])
        self.assertEqual(
            result["cells"],
            [
                cell("Name", 1) | {"words": [2], "flags": []},
                cell("Qty", 2) | {"words": [3], "flags": []},
                {"row": 2, "column": 2, "text": "0,70", "words": [1], "flags": ["low_confidence"]},
            ],
        )

    def test_explicit_edges_group_words_and_keep_every_box(self):
        reading = {
            "words": [
                word("ink", 12),
                word("Blue"),
                word("7", 20),
                word("border", 18, 20),
                word("outside", 30, 30),
                word("overlap", 21),
            ]
        }
        result = table(reading, columns=[0, 20, 30])
        self.assertEqual(
            result["cells"],
            [
                cell("Blue ink", 1) | {"words": [2, 1], "flags": []},
                cell("7 overlap", 2) | {"words": [3, 6], "flags": ["overlapping_words"]},
            ],
        )
        self.assertEqual(
            result["unplaced"],
            [{"word": 4, "row": 2, "column": None}, {"word": 5, "row": 3, "column": None}],
        )
        self.assertEqual(
            compare_readings(result, result)["review"]["first"]["unplaced"], result["unplaced"]
        )

    def test_spanning_word_does_not_force_a_merge(self):
        words = [word(), word("B", 20, 20), word("wide", width=30), word("tall", height=30)]
        self.assertEqual(
            table({"words": words})["unplaced"],
            [{"word": 3, "row": 1, "column": None}, {"word": 4, "row": None, "column": 1}],
        )

    def test_invalid_geometry_confidence_and_rules(self):
        for change in [
            {"width": 0},
            {"top": -1},
            {"left": False},
            {"height": 2.5},
            {"confidence": True},
            {"confidence": -1},
            {"confidence": 101},
            {"confidence": float("nan")},
            {"confidence": float("inf")},
            {"text": " "},
            {"unknown": 1},
        ]:
            with self.subTest(change=change), self.assertRaises(LibraryError):
                table({"words": [word() | change]})
        for edges in [[], [0], [0, 2, 2], [0, False], [0, 1.5], [-1, 5], [7, 2]]:
            with self.subTest(edges=edges), self.assertRaises(LibraryError):
                table({"words": [word()]}, columns=edges)

    def test_ocr_round_trip_and_consistency(self):
        data = ocr()
        result = table(data)
        self.assertEqual(result["cells"][1]["flags"], data["flags"])
        report = compare_readings(result, json.loads(json.dumps(result)))
        self.assertEqual(report["differences"], [])
        self.assertEqual(report["citations"]["first"], data["citation"])
        self.assertEqual(report["review"]["second"]["cells"], [result["cells"][1]])
        for change in [
            {"text": "broken"},
            {"width": 9},
            {"height": False},
            {"extra": 3},
            {"citation": {}},
            {"words": list(reversed(data["words"]))},
        ]:
            with self.subTest(change=change), self.assertRaises(LibraryError):
                table(data | change)
        for change in [{"row": True}, {"text": "edited"}]:
            modified = deepcopy(result)
            modified["cells"][0].update(change)
            with self.assertRaises(LibraryError):
                compare_readings(result, modified)


class ComparisonTests(unittest.TestCase):
    def test_numeric_sign_and_token_with_exact_line_and_column(self):
        report = compare_readings({"text": "Blue\n-2.50 lap"}, {"text": "Blue\n2.50 cap"})
        numeric, token = report["differences"]
        self.assertEqual(numeric["kind"], "numeric")
        self.assertEqual(numeric["first"], {"line": 2, "column": 1, "text": "-2.50"})
        self.assertEqual(token["kind"], "token")
        self.assertEqual(token["second"], {"line": 2, "column": 6, "text": "cap"})
        self.assertEqual(compare_readings(ocr(), {"text": "Ink\n-0.20"})["differences"], [])

    def test_empty_readings_carry_review_warnings(self):
        empty = ocr() | {"text": "", "words": [], "flags": ["no_words"]}
        report = compare_readings(empty, {"text": ""})
        self.assertEqual(report["review"]["first"]["flags"], ["no_words"])
        self.assertEqual(report["review"]["second"]["flags"], ["no_text"])
        self.assertEqual(table(empty)["cells"], [])
        with self.assertRaises(LibraryError):
            table({"words": []})

    def test_missing_value_whitespace_and_disjoint_citations(self):
        report = compare_readings({"text": "1  a"}, {"text": "1 "})
        self.assertEqual([item["first"]["text"] for item in report["differences"]], ["  ", "a"])
        self.assertIsNone(report["differences"][-1]["second"])
        changed = ocr()
        changed["citation"]["revision"] = "B"
        with self.assertRaises(LibraryError):
            compare_readings(ocr(), changed)

    def test_swapped_values_and_repetition(self):
        first = {"cells": [cell("1", 1), cell("2", 2), cell("X", 3), cell("X", 4)]}
        second = {"cells": [cell("2", 1), cell("1", 2), cell("X", 5)]}
        report = compare_readings(first, second)
        self.assertEqual(len(report["differences"]), 5)
        self.assertEqual(
            report["possible_moves"],
            [
                {"first": cell("1", 1), "second": cell("1", 2)},
                {"first": cell("2", 2), "second": cell("2", 1)},
            ],
        )

    def test_reject_mixed_inputs_and_duplicate_positions(self):
        data = {"cells": [cell("secret", 1)]}
        bad = [
            {"cells": [cell("secret", 1), cell("2", 1)]},
            {"cells": [cell("red", True)]},
            {"cells": []},
            {"text": "secret"},
            data | {"extra": "secret"},
        ]
        for item in bad:
            with self.assertRaises(LibraryError) as exc:
                compare_readings(data, item)
            self.assertNotIn("secret", str(exc.exception))


def observe(sample, errors):
    return [{"id": key, "outcome": "error" if i < errors else "ok"} for i, key in enumerate(sample)]


class SamplingTests(unittest.TestCase):
    def test_stable_draw_and_strict_binding_to_sample(self):
        population = list("abcde")
        plan = quality(population, seed="demo", size=3)
        self.assertEqual(plan, quality(population[::-1], seed="demo", size=3))
        self.assertEqual(plan["sample"], ["d", "e", "b"])
        answer = {"id": "d", "outcome": "ok"}
        for invalid in [
            None,
            [answer, answer],
            [answer | {"id": "a"}],
            [answer | {"outcome": "unknown"}],
            [answer | {"extra": 1}],
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(LibraryError):
                quality(population, seed="demo", size=3, observations=invalid)
        for pop, size in [
            ([], 1),
            (["a", "a"], 1),
            ([" a"], 1),
            (population, True),
            (population, 0),
            (population, 6),
        ]:
            with self.assertRaises(LibraryError):
                quality(pop, seed="demo", size=size)

    def test_unresolved_and_missing_expand_census_bounds(self):
        observed = observe(["a", "b"], 1) + [{"id": "c", "outcome": "unresolved"}]
        report = quality(list("abcd"), size=4, seed="demo", observations=observed)
        self.assertEqual(report["counts"], {"ok": 1, "error": 1, "unresolved": 1, "unobserved": 1})
        self.assertEqual(report["population_errors_95"], [1, 3])
        self.assertEqual(report["population_error_rate_95"], [0.25, 0.75])

    def test_bounds_by_exhaustive_enumeration_of_all_subsets(self):
        # For each possible number of errors, count both tails directly.
        n = 12
        population = [str(i) for i in range(n)]
        for size in (1, 4, 6, 11, 12):
            draws = list(combinations(range(n), size))
            sample = quality(population, size=size, seed="demo")["sample"]
            for errors in range(size + 1):
                possible = []
                for total in range(n + 1):
                    counts = [sum(i < total for i in draw) for draw in draws]
                    if min(
                        sum(c <= errors for c in counts), sum(c >= errors for c in counts)
                    ) * 40 >= len(draws):
                        possible.append(total)
                report = quality(
                    population, size=size, seed="demo", observations=observe(sample, errors)
                )
                self.assertEqual(report["population_errors_95"], [min(possible), max(possible)])

    def test_zero_sample_errors_do_not_certify_other_items(self):
        population = [str(i) for i in range(100)]
        sample = quality(population, size=10, seed="demo")["sample"]
        report = quality(population, size=10, seed="demo", observations=observe(sample, 0))
        self.assertEqual(report["population_errors_95"], [0, 29])


class CommandTests(unittest.TestCase):
    def test_offline_round_trip(self):
        parser = argparse.ArgumentParser()
        register(parser.add_subparsers(required=True))

        def run(*argv):
            args = parser.parse_args(list(map(str, argv)))
            return args.handler(args)

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            path.write_text(json.dumps({"words": [word()]}), encoding="utf-8")
            with self.assertRaises(LibraryError):
                run("table", path, "--columns", 0, 10, "--columns", 0, 20)
            result = run("table", path, "--columns", 0, 10)
            path.write_text(json.dumps(result), encoding="utf-8")
            self.assertEqual(run("compare-readings", path, path)["differences"], [])
            path.write_text('["a","b","c","d","e"]', encoding="utf-8")
            obs = Path(tmp) / "checks.json"
            obs.write_text(json.dumps(observe(["d", "e", "b"], 1)), encoding="utf-8")
            report = run("quality", path, "--size", 3, "--seed", "demo", "--observations", obs)
            self.assertEqual(report["population_errors_95"], [1, 3])
