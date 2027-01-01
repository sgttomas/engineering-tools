"""A matched sample, held-out synthetic evidence and a small local callable."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from englib.comparison import compare_models, measure, profile, roster_hash
from englib.inventory import read_json
from englib.library import load
from englib.model import LibraryError
from englib.output import write_json
from tests.test_workflow import DEMO, invoke

USAGE = {"latency_ms": 5.5, "input_tokens": 4, "output_tokens": 2}


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.inventory = DEMO / "inventory.json"
        self.sources = load(self.inventory)
        question = read_json(DEMO / "evaluation.json")[0]
        self.keys = [
            question | {"id": key, "question": f"Private test question {key}?"} for key in "abcdef"
        ]
        self.public = [{k: row[k] for k in ("id", "question")} for row in self.keys]
        self.run_data = {
            "configuration": "demo",
            "roster_sha256": roster_hash(self.public),
            "records": [],
        }
        self.correct = read_json(DEMO / "predictions.json")[0] | {"id": "a"}

    def compare(self, left, right):
        return compare_models(DEMO, self.sources, self.keys, left, right)

    def test_fixed_denominator_and_joint_costs(self):
        hit = self.correct
        left = self.run_data | {
            "records": [
                hit | USAGE,
                hit | {"id": "b"},
                hit | USAGE | {"id": "c", "latency_ms": 500},
                hit | {"id": "d", "citations": []},
                {"id": "e", "error": True},
            ]
        }
        right = self.run_data | {
            "configuration": "other",
            "records": [
                {"id": "f", "answer": None, "citations": []},
                hit | {"id": "d"},
                hit | {"id": "c", "answer": "Different"},
                hit | USAGE | {"id": "b", "input_tokens": 900},
                hit | USAGE | {"latency_ms": 6, "input_tokens": 3},
            ],
        }
        report = self.compare(left, right)
        base, candidate = report["baseline"], report["candidate"]
        for run in base, candidate:
            self.assertEqual(run["total"], 6)
            self.assertEqual(run["passed"], 3)
            self.assertEqual(run["wrong"], 1)
            self.assertEqual(run["omitted"], 1)
            self.assertEqual(run["usage"]["measured"], 2)
        self.assertEqual(base["errors"], 1)
        self.assertEqual(candidate["abstained"], 1)
        self.assertEqual(base["answer_matches"], 4)
        self.assertEqual(base["citation_matches"], 3)
        self.assertEqual(candidate["answer_matches"], 3)
        self.assertEqual(candidate["citation_matches"], 4)
        self.assertEqual(base["usage"]["p95_ms"], 500)
        self.assertEqual(candidate["usage"]["input_tokens"], 903)
        paired = report["paired"]
        self.assertEqual(paired["both_passed"], 2)
        self.assertEqual(paired["baseline_only"], 1)
        self.assertEqual(paired["candidate_only"], 1)
        self.assertEqual(paired["neither_passed"], 2)
        usage = paired["both_passed_usage"]
        self.assertEqual(
            usage["baseline"],
            {"measured": 1, "median_ms": 5.5, "p95_ms": 5.5, "input_tokens": 4, "output_tokens": 2},
        )
        self.assertEqual(usage["candidate"]["median_ms"], 6)
        self.assertEqual(usage["candidate"]["input_tokens"], 3)
        left["records"].reverse()
        self.keys.reverse()
        self.assertEqual(self.compare(left, right), report)
        for secret in ("Amber", "test-sheet-1", "Private test question", "Different"):
            self.assertNotIn(secret, json.dumps(report))

    def test_all_omitted_or_all_failed(self):
        errors = [{"id": row["id"], "error": True} for row in self.public]
        report = self.compare(self.run_data, self.run_data | {"records": errors})
        self.assertEqual(report["baseline"]["omitted"], 6)
        self.assertEqual(report["candidate"]["errors"], 6)
        self.assertEqual(report["candidate"]["omitted"], 0)
        self.assertEqual(report["paired"]["neither_passed"], 6)
        self.assertIsNone(report["baseline"]["usage"]["input_tokens"])
        self.assertIsNone(report["paired"]["both_passed_usage"]["candidate"]["p95_ms"])

    def test_roster_requires_key_free_questions_and_matches_exact_text(self):
        for invalid in ([], self.keys, self.public * 2, [None], [self.public[0] | {"id": ""}]):
            with self.assertRaises(LibraryError):
                roster_hash(invalid)
        changed = self.public[:-1] + [self.public[-1] | {"question": "Changed?"}]
        wrong = self.run_data | {"roster_sha256": roster_hash(changed)}
        with self.assertRaises(LibraryError):
            self.compare(wrong, self.run_data)
        self.assertEqual(roster_hash(self.public), roster_hash(self.public[::-1]))

    def test_evaluation_key_required_even_if_there_are_no_answers(self):
        self.keys = read_json(DEMO / "training.json")
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            with self.assertRaisesRegex(LibraryError, "outside the requested use"):
                self.compare(self.run_data, self.run_data)
        self.keys = read_json(DEMO / "evaluation.json")
        self.keys[0]["answer"] = "Invented"
        with self.assertRaisesRegex(LibraryError, "Text does not match"):
            self.compare(self.run_data, self.run_data)

    def test_invalid_submissions_and_measurements_fail_the_comparison(self):
        hit = self.correct
        for bad in (
            None,
            {},
            [None],
            [hit, hit],
            [hit, {"id": "a", "error": True}],
            [{"id": "not-in-roster", "error": True}],
            [{"id": "a", "error": 1}],
            [hit | {"error": True}],
            [hit | {"answer": None}],
            [hit | {"text": "secret"}],
            [hit | {"latency_ms": 1}],
            [hit | USAGE | {"input_tokens": -1}],
            [hit | USAGE | {"output_tokens": 1.0}],
            [hit | USAGE | {"input_tokens": True}],
            [hit | USAGE | {"latency_ms": float("inf")}],
        ):
            with self.assertRaises(LibraryError):
                self.compare(self.run_data, self.run_data | {"records": bad})
        for bad in (None, self.run_data | {"extra": 1}, self.run_data | {"configuration": " "}):
            with self.assertRaises(LibraryError):
                self.compare(bad, self.run_data)

    def test_cli_roster_to_comparison(self):
        with TemporaryDirectory() as folder:
            public = Path(folder) / "public.json"
            run = Path(folder) / "submission.json"
            keys = DEMO / "evaluation.json"
            row = read_json(keys)[0]
            write_json(public, [{"id": row["id"], "question": row["question"]}])
            result = invoke("roster-hash", public)
            write_json(
                run,
                {
                    "roster_sha256": result["roster_sha256"],
                    "configuration": "local",
                    "records": read_json(DEMO / "predictions.json"),
                },
            )
            report = invoke("compare-models", self.inventory, keys, run, run, "--seed", "study")
            self.assertEqual(report["paired"]["both_passed"], 1)
            error = invoke("roster-hash", keys, fails=True)
            self.assertNotIn("Amber", error)


class ProfilerTests(unittest.TestCase):
    record = {
        "configuration": "demo",
        "cold_ms": 4.5,
        "warm_ms": [1.0, 2.0],
        "peak_rss_bytes": 1024,
    }

    def test_callable_first_and_warm_calls(self):
        calls = []

        def local():
            calls.append(1)
            return "discarded"

        clock = [0, 4_500_000, 5_000_000, 6_000_000, 7_000_000, 9_000_000]
        with (
            patch("englib.comparison.perf_counter_ns", side_effect=clock),
            patch("englib.comparison._peak_rss_bytes", return_value=1024),
        ):
            record = measure(local, configuration="demo", warm_calls=2)
        self.assertEqual(record, self.record)
        self.assertEqual(len(calls), 3)
        report = profile(record)
        self.assertEqual(report["warm_median_ms"], 1.5)
        self.assertEqual(report["warm_p95_ms"], 2)
        self.assertEqual(report["checks"], {})

    def test_real_timer_and_private_failures(self):
        result = profile(measure(lambda: 1 + 1, configuration="local", warm_calls=1))
        self.assertGreaterEqual(result["cold_ms"], 0)
        self.assertGreaterEqual(result["warm_median_ms"], 0)
        self.assertEqual(result["warm_calls"], 1)

        def failed():
            raise ValueError("private model path")

        with self.assertRaises(LibraryError) as error:
            measure(failed, configuration="secret")
        self.assertNotIn("private", str(error.exception))
        self.assertNotIn("secret", str(error.exception))
        for count in (True, -1, 0, 3.5):
            with self.assertRaises(LibraryError):
                measure(failed, configuration="x", warm_calls=count)

    def test_deferred_work_would_give_a_misleading_time(self):
        async def deferred():
            return 1

        for adapter in (deferred, lambda: iter([1, 2])):
            with self.assertRaisesRegex(LibraryError, "finish"):
                measure(adapter, configuration="local")

    def test_peak_memory_platform_units(self):
        resource = SimpleNamespace(RUSAGE_SELF=0, getrusage=lambda _: SimpleNamespace(ru_maxrss=2))
        for system, expected in (("darwin", 2), ("linux", 2048), ("unknown", None)):
            with (
                patch.dict("sys.modules", {"resource": resource}),
                patch("sys.platform", system),
            ):
                record = measure(lambda: None, configuration="local", warm_calls=1)
            self.assertEqual(record["peak_rss_bytes"], expected)

    def test_limit_equality_failures_unknown_memory_and_nearest_rank(self):
        budgets = {"cold_ms": 4.5, "warm_p95_ms": 18, "peak_rss_bytes": 10}
        record = self.record | {"warm_ms": list(range(20, 0, -1)), "peak_rss_bytes": None}
        result = profile(record, budgets=budgets)
        self.assertEqual(result["warm_p95_ms"], 19)
        self.assertIs(result["checks"]["cold_ms"]["within"], True)
        self.assertIs(result["checks"]["warm_p95_ms"]["within"], False)
        self.assertIsNone(result["checks"]["peak_rss_bytes"]["within"])

    def test_invalid_profile_or_limits(self):
        for bad in (
            {"extra": True},
            {"peak_rss_bytes": False},
            {"peak_rss_bytes": 0},
            {"warm_ms": []},
            {"warm_ms": [float("nan")]},
            {"cold_ms": float("inf")},
            {"warm_ms": [-0.5]},
            {"warm_ms": [True]},
            {"cold_ms": "1"},
            {"configuration": ""},
        ):
            with self.assertRaises(LibraryError):
                profile(self.record | bad)
        for bad in ([], {}, {"unknown": 1}, {"cold_ms": -1}, {"peak_rss_bytes": 5.1}):
            with self.assertRaises(LibraryError):
                profile(self.record, budgets=bad)

    def test_cli_measurements_and_budgets(self):
        with TemporaryDirectory() as folder:
            path, budgets = Path(folder) / "run.json", Path(folder) / "limits.json"
            write_json(path, self.record)
            write_json(budgets, {"peak_rss_bytes": 1023})
            result = invoke("profile", path, "--budgets", budgets)
            self.assertIs(result["checks"]["peak_rss_bytes"]["within"], False)
            self.assertEqual(invoke("profile", path), profile(self.record))
            budgets.write_text("null")
            invoke("profile", path, "--budgets", budgets, fails=True)
