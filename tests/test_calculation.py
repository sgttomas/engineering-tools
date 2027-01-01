"""Independent arithmetic on invented quantities."""

import argparse
import json
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from englib.calculation import check_calculation, register
from englib.model import LibraryError


def q(value, unit="m"):
    return {"value": value, "unit": unit}


def spec(expression="x", inputs=None, **changes):
    check = {"id": "result", "expression": expression, "unit": "m", "absolute": 0, "relative": 0}
    return {"inputs": {"x": q(1)} if inputs is None else inputs, "checks": [check | changes]}


def issues(rules, stated):
    return check_calculation(rules, {"result": stated})["issues"][0]


def run_json(rules, stated):
    parser = argparse.ArgumentParser()
    register(parser.add_subparsers())
    args = parser.parse_args(["check-calculation", "rules.json", "stated.json"])
    with patch.object(Path, "read_bytes", side_effect=[rules.encode(), stated.encode()]):
        return args.handler(args)


class CalculationTests(unittest.TestCase):
    def test_recompute_across_units_and_report_by_check_order(self):
        inputs = {"force": q(2, "kN"), "width": q(50, "mm"), "length": q(2, "cm")}
        area = ["*", "width", "length"]
        rules = spec(["/", "force", area], inputs, unit="MPa")
        rules["checks"].append(spec(area, inputs, unit="mm2", id="area")["checks"][0])
        stated = {"area": q(10, "cm2"), "result": q(2000, "kPa")}
        expected = {"total": 2, "passed": 2, "omitted": 0, "issues": [[], []]}
        self.assertEqual(check_calculation(rules, stated), expected)
        self.assertEqual(run_json(json.dumps(rules), json.dumps(stated)), expected)
        stated["result"]["unit"] = "Pa"
        del stated["area"]
        self.assertEqual(
            check_calculation(rules, stated),
            {
                "total": 2,
                "passed": 0,
                "omitted": 1,
                "issues": [["outside_tolerance"], ["omitted"]],
            },
        )

    def test_nested_operations_and_dimensionless_conversion(self):
        data = {"a": q(0.1), "b": q(20, "cm"), "c": q(600, "mm")}
        ratio = ["/", ["-", "c", ["+", "a", "b"]], "c"]
        self.assertEqual(issues(spec(ratio, data, unit="1"), q(50, "%")), [])
        force = spec(["*", "m", "a"], {"m": q(500, "g"), "a": q(4, "m/s2")}, unit="N")
        self.assertEqual(issues(force, q(0.002, "kN")), [])

    def test_tolerance_uses_recomputed_magnitude_and_larger_allowance(self):
        self.assertEqual(issues(spec(absolute=0.1, relative=0.02), q(110, "cm")), [])
        self.assertEqual(
            issues(spec(absolute=0.1, relative=0.02), q(111, "cm")), ["outside_tolerance"]
        )
        negative = spec(inputs={"x": q(-10)}, absolute=0.1, relative=0.1)
        self.assertEqual(issues(negative, q(-11)), [])
        self.assertEqual(issues(negative, q(-11.1)), ["outside_tolerance"])
        zero = spec(inputs={"x": q(0)}, relative=1)
        self.assertEqual(issues(zero, q(0.00001)), ["outside_tolerance"])

    def test_bounds_cover_both_sides_even_with_large_tolerance_or_omission(self):
        self.assertEqual(issues(spec(minimum=1, maximum=1), q(100, "cm")), [])
        self.assertEqual(issues(spec(minimum=1, absolute=1), q(99, "cm")), ["stated_out_of_bounds"])
        rules = spec(maximum=0.9, absolute=1)
        self.assertEqual(issues(rules, q(900, "mm")), ["calculated_out_of_bounds"])
        self.assertEqual(issues(rules, q(1)), ["calculated_out_of_bounds", "stated_out_of_bounds"])
        self.assertEqual(
            check_calculation(rules, {})["issues"], [["calculated_out_of_bounds", "omitted"]]
        )

    def test_bad_reference_rejected_even_when_stated_is_empty(self):
        mixed = {"x": q(1), "t": q(2, "s")}
        for rules in [
            spec(["+", "x", "t"], mixed),
            spec(["-", "x", "t"], mixed),
            spec(["*", "x", "x"]),
            spec(["/", "x", ["-", "x", "x"]]),
            spec("missing"),
            spec("x + 1"),
            spec(["exec", "x", "x"]),
            spec(["+", "x"]),
            spec(["+", "x", "x", "x"]),
            spec(42),
            spec(unit=[]),
            spec(unit="seconds"),
            spec(unit="kg"),
            spec(minimum=2, maximum=1),
            spec(absolute=-1),
            spec(relative=-0.01),
            spec(inputs=mixed),
            spec(inputs={}),
            spec(id=" "),
        ]:
            with self.subTest(rules=rules), self.assertRaises(LibraryError):
                check_calculation(rules, {})
        self.assertEqual(issues(spec(), q(1, "s")), ["incompatible_unit"])

    def test_strict_fields_and_identifiers(self):
        rules = spec()
        for bad in [
            None,
            {},
            rules | {"extra": 1},
            rules | {"checks": []},
            rules | {"checks": rules["checks"] * 2},
            spec(extra=""),
        ]:
            with self.assertRaises(LibraryError):
                check_calculation(bad, {})
        for field in rules["checks"][0]:
            bad = spec()
            del bad["checks"][0][field]
            with self.assertRaises(LibraryError):
                check_calculation(bad, {})
        for data in [
            None,
            [],
            {"secret": q(1)},
            {"result": None},
            {"result": {"value": 1}},
            {"result": q(1) | {"secret": 1}},
            {"result": q(1, "secret")},
        ]:
            with self.assertRaises(LibraryError) as exc:
                check_calculation(rules, data)
            self.assertNotIn("secret", str(exc.exception))
        with self.assertRaises(LibraryError):
            run_json(json.dumps(rules), '{"result": {}, "result": {}}')

    def test_finite_numbers_only(self):
        for bad in [
            True,
            False,
            "1",
            [],
            None,
            float("inf"),
            float("nan"),
            Decimal("sNaN"),
            Decimal("1e-513"),
            Decimal("1e513"),
            10**512,
        ]:
            with self.assertRaises(LibraryError):
                issues(spec(), q(bad))
            for field in ["relative", "absolute", "minimum", "maximum"]:
                with self.assertRaises(LibraryError):
                    check_calculation(spec(**{field: bad}), {})
            with self.assertRaises(LibraryError):
                check_calculation(spec(inputs={"x": q(bad)}), {})

    def test_json_decimals_survive_float_rounding_and_underflow(self):
        for expected, value in [(1, "1.0000000000000000001"), (0, "1e-400")]:
            result = run_json(
                json.dumps(spec(inputs={"x": q(expected)})),
                '{"result":{"value":' + value + ',"unit":"m"}}',
            )
            self.assertEqual(result["issues"], [["outside_tolerance"]])
        for raw in ["1e999999999999999999999999999", "NaN", "Infinity"]:
            with self.assertRaises(LibraryError):
                run_json(json.dumps(spec()), '{"result":{"value":' + raw + ',"unit":"m"}}')

    def test_expression_limits(self):
        deep = wide = "x"
        for _ in range(33):
            deep = ["+", deep, "x"]
        for _ in range(9):
            wide = ["+", wide, wide]
        huge = ["*", "x", "x"]
        huge = ["*", ["*", huge, huge], ["*", huge, huge]]
        for node in (deep, wide, huge):
            with self.assertRaisesRegex(LibraryError, "limit"):
                check_calculation(spec(node, {"x": q(10**500, "1")}, unit="1"), {})
