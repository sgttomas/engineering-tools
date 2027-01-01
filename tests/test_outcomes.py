"""Check membership, missing measurements and the Models R&D counterexample."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.comparison import roster_hash
from englib.model import LibraryError
from englib.outcomes import compare_outcomes
from englib.output import write_json
from tests.test_workflow import invoke


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.questions = [{"id": k, "question": f"Which marker is on sheet {k}?"} for k in "ABCD"]

        def run(name, passed, costs):
            return {
                "configuration": name,
                "tokenizer": "example-v1",
                "roster_sha256": roster_hash(self.questions),
                "records": [
                    q | {"outcome": "passed" if q["id"] in passed else "wrong", "output_tokens": n}
                    for q, n in zip(self.questions, costs, strict=True)
                ],
            }

        self.base = run("base", "ABCD", [100, 100, 1000, 100])
        self.edit = run("edit", "ABC", [120, 120, 10, 90])
        self.control = run("control", "ABD", [100, 100, 90, 100])

    def compare(self):
        return compare_outcomes(self.questions, self.base, self.edit, self.control)

    def test_three_distinct_questions(self):
        report = self.compare()
        self.assertEqual(report["total"], 4)
        self.assertEqual(report["recorded_by_all"], 4)
        for name, passed, tokens in [("base", 4, 1300), ("edit", 3, 340), ("control", 3, 390)]:
            run = report["runs"][name]
            self.assertEqual(run["passed"], passed)
            self.assertEqual(run["observed_output_tokens"], tokens)
        edit, control = report["pairs"]["edit"], report["pairs"]["control"]
        self.assertEqual(edit["passed_ids"], list("ABC"))
        self.assertEqual(edit["output_tokens"], {"base": 1200, "edit": 250})
        self.assertEqual(control["passed_ids"], list("ABD"))
        self.assertEqual(control["output_tokens"], {"base": 300, "control": 300})
        common = report["common"]
        self.assertEqual(common["passed_ids"], list("AB"))
        self.assertEqual(common["measured_ids"], list("AB"))
        self.assertEqual(common["output_tokens"], {"base": 200, "edit": 240, "control": 200})
        self.assertEqual(common["delta_from_baseline"], {"edit": 40, "control": 0})
        self.assertEqual(
            {tuple(r["passed_by"]): r["count"] for r in report["pass_patterns"]},
            {("base", "control", "edit"): 2, ("base", "edit"): 1, ("base", "control"): 1},
        )

    def test_preserve_an_actual_saving_and_ignore_record_order(self):
        for record in self.edit["records"][:2]:
            record["output_tokens"] = 80
        expected = self.compare()
        self.assertEqual(expected["common"]["delta_from_baseline"]["edit"], -40)
        self.questions.reverse()
        self.base["records"].reverse()
        self.edit["records"].insert(0, self.edit["records"].pop())
        self.assertEqual(
            compare_outcomes(self.questions, self.base, self.control, self.edit), expected
        )

    def test_a_gain_and_an_omission_on_different_cases_stay_distinguishable(self):
        for run in (self.base, self.control):
            for row in run["records"][1:]:
                row["outcome"] = "wrong"
        first, second, third = self.edit["records"][:3]
        self.edit["records"] = [first, second]
        saved_b = self.compare()
        self.edit["records"] = [first, third | {"output_tokens": second["output_tokens"]}]
        saved_c = self.compare()
        for field in ("runs", "pairs", "pass_patterns", "common"):
            self.assertEqual(saved_b[field], saved_c[field])
        self.assertNotEqual(saved_b, saved_c)
        self.assertEqual(saved_b["by_case"]["B"]["edit"], "passed")
        self.assertEqual(saved_c["by_case"]["B"]["edit"], "omitted")
        self.assertEqual(
            saved_c["by_case"]["C"], {"base": "wrong", "control": "wrong", "edit": "passed"}
        )

    def test_missing_usage_changes_only_the_measurable_subset(self):
        del self.control["records"][1]["output_tokens"]
        report = self.compare()
        common = report["common"]
        self.assertEqual(common["passed"], 2)
        self.assertEqual(common["measured_ids"], ["A"])
        self.assertEqual(common["output_tokens"], {"base": 100, "edit": 120, "control": 100})
        self.assertEqual(common["missing_measurements"], {"base": 0, "edit": 0, "control": 1})
        self.assertEqual(report["pairs"]["edit"]["measured_ids"], list("ABC"))
        self.assertEqual(report["runs"]["control"]["missing_measurements"], 1)
        del self.base["records"][1]["output_tokens"]
        self.assertEqual(self.compare()["common"]["measured"], 1)
        del self.edit["records"][0]["output_tokens"]
        common = self.compare()["common"]
        self.assertEqual(common["passed_ids"], list("AB"))
        self.assertEqual(common["measured_ids"], [])
        self.assertIsNone(common["output_tokens"])
        self.assertIsNone(common["delta_from_baseline"])

    def test_different_tokenizer_preserves_other_pairs(self):
        self.control["tokenizer"] = "example-v2"
        report = self.compare()
        self.assertFalse(report["common"]["same_tokenizer"])
        self.assertEqual(report["common"]["passed"], 2)
        self.assertIsNone(report["common"]["delta_from_baseline"])
        self.assertIsNone(report["pairs"]["control"]["output_tokens"])
        self.assertEqual(report["pairs"]["edit"]["delta_from_baseline"], {"edit": -950})

    def test_another_required_run_changes_only_the_joint_comparison(self):
        fourth = self.base | {"configuration": "extra", "records": self.base["records"][1:]}
        report = compare_outcomes(self.questions, self.control, self.edit, self.base, fourth)
        self.assertEqual(report["baseline"], "control")
        self.assertEqual(report["recorded_by_all"], 3)
        self.assertEqual(report["pairs"]["edit"]["passed_ids"], list("AB"))
        self.assertEqual(report["pairs"]["extra"]["passed_ids"], list("BD"))
        self.assertEqual(report["common"]["passed_ids"], ["B"])
        self.assertEqual(
            report["common"]["delta_from_baseline"], {"base": 0, "edit": 20, "extra": 0}
        )

    def test_distinguish_outcomes_and_keep_the_assigned_denominator(self):
        self.base["records"] = []
        self.edit["records"].pop()
        for row, outcome in zip(
            self.edit["records"], ["invalid", "tool_error", "abstained"], strict=True
        ):
            row["outcome"] = outcome
        self.control["records"][0]["outcome"] = "infrastructure_error"
        report = self.compare()
        self.assertEqual(report["total"], 4)
        self.assertEqual(report["recorded_by_all"], 0)
        self.assertEqual(report["runs"]["base"]["omitted"], 4)
        self.assertIsNone(report["runs"]["base"]["observed_output_tokens"])
        edit = report["runs"]["edit"]
        for outcome in ("omitted", "invalid", "tool_error", "abstained"):
            self.assertEqual(edit[outcome], 1)
        self.assertEqual(edit["wrong"], 0)
        self.assertEqual(edit["observed_output_tokens"], 250)
        self.assertEqual(report["runs"]["control"]["infrastructure_error"], 1)
        self.assertEqual(report["runs"]["control"]["wrong"], 1)
        self.assertIn({"passed_by": [], "count": 2}, report["pass_patterns"])
        self.assertEqual(report["common"]["passed"], 0)
        self.assertIsNone(report["common"]["output_tokens"])

    def test_zero_is_observed_and_only_two_runs_are_needed(self):
        self.edit["records"] = [self.edit["records"][0] | {"output_tokens": 0}]
        report = compare_outcomes(self.questions, self.base, self.edit)
        self.assertEqual(report["common"], report["pairs"]["edit"])
        self.assertEqual(report["common"]["output_tokens"]["edit"], 0)
        self.assertEqual(report["runs"]["edit"]["observed_output_tokens"], 0)
        self.assertEqual(report["recorded_by_all"], 1)

    def test_refuse_invalid_or_ambiguous_runs(self):
        with self.assertRaises(LibraryError):
            compare_outcomes(self.questions, self.base)
        for bad in (
            None,
            {"paired": {"both_passed": 3}},
            self.base,
            self.edit | {"roster_sha256": "different"},
            self.edit | {"tokenizer": ""},
            self.edit | {"records": {}},
            self.edit | {"records": self.edit["records"] * 2},
            self.edit | {"other": 1},
        ):
            with self.subTest(bad=bad), self.assertRaises(LibraryError):
                compare_outcomes(self.questions, self.base, bad)

    def test_refuse_wrong_inputs_even_if_the_assigned_hash_matches(self):
        row = self.edit["records"][0]
        for change in (
            {"question": row["question"].lower()},
            {"id": "extra"},
            {"outcome": "omitted"},
            {"outcome": True},
            {"answer": "secret"},
            *({"output_tokens": v} for v in (None, 12.0, -1, True, 2**63, "5")),
        ):
            with self.subTest(change=change), self.assertRaises(LibraryError):
                compare_outcomes(self.questions, self.base, self.edit | {"records": [row | change]})

    def test_cli_and_private_diagnostics(self):
        with TemporaryDirectory() as folder:
            paths = [Path(folder) / x for x in ("questions", "base", "edit", "control")]
            for path, data in zip(
                paths, (self.questions, self.base, self.edit, self.control), strict=True
            ):
                write_json(path, data)
            result = invoke("compare-outcomes", *paths)
            self.assertEqual(result, self.compare())
            self.assertNotIn("Which marker", json.dumps(result))
            self.control["records"][0]["question"] = "Secret question"
            paths[-1].write_text(json.dumps(self.control))
            error = invoke("compare-outcomes", *paths, fails=True)
            self.assertNotIn("Secret", error)
            self.assertNotIn(folder, error)
