"""Join previously graded results without scoring predictions or ranking deployments."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .comparison import _validate_metric, roster_hash
from .inventory import label, read_json
from .model import LibraryError

_OUTCOMES = ("passed", "wrong", "abstained", "invalid", "tool_error", "infrastructure_error")


def _records(records: object, roster: dict[str, str]) -> dict[str, dict]:
    if not isinstance(records, list):
        raise LibraryError("Expected a list of graded records")
    rows = {}
    required = {"id", "question", "outcome"}
    for row in records:
        if not isinstance(row, dict) or not required <= row.keys() <= required | {"output_tokens"}:
            raise LibraryError("Unexpected or missing graded record field")
        key = label(row["id"])
        if key in rows or key not in roster or roster[key] != row["question"]:
            raise LibraryError("Duplicate, unknown or changed question")
        if row["outcome"] not in _OUTCOMES:
            raise LibraryError("Unknown outcome")
        if "output_tokens" in row:
            _validate_metric("output_tokens", row["output_tokens"])
        rows[key] = row
    return rows


def _summary(rows: dict[str, dict], total: int, tokenizer: str) -> dict:
    counts = Counter(row["outcome"] for row in rows.values())
    costs = [row["output_tokens"] for row in rows.values() if "output_tokens" in row]
    return {
        "tokenizer": tokenizer,
        "recorded": len(rows),
        "omitted": total - len(rows),
        **{outcome: counts[outcome] for outcome in _OUTCOMES},
        "measured": len(costs),
        "missing_measurements": len(rows) - len(costs),
        "observed_output_tokens": sum(costs) if costs else None,
    }


def _shared(runs: dict[str, dict], summaries: dict[str, dict]) -> dict:
    baseline = next(iter(runs))
    passed = {
        key
        for key in runs[baseline]
        if all(key in rows and rows[key]["outcome"] == "passed" for rows in runs.values())
    }
    missing = {
        name: {key for key in passed if "output_tokens" not in rows[key]}
        for name, rows in runs.items()
    }
    measured = passed.difference(*missing.values())
    same_tokenizer = len({summaries[name]["tokenizer"] for name in runs}) == 1
    totals = deltas = None
    if measured and same_tokenizer:
        totals = {
            name: sum(rows[key]["output_tokens"] for key in measured) for name, rows in runs.items()
        }
        deltas = {name: n - totals[baseline] for name, n in totals.items() if name != baseline}
    return {
        "passed": len(passed),
        "passed_ids": sorted(passed),
        "measured": len(measured),
        "measured_ids": sorted(measured),
        "missing_measurements": {name: len(keys) for name, keys in missing.items()},
        "same_tokenizer": same_tokenizer,
        "output_tokens": totals,
        "delta_from_baseline": deltas,
    }


def compare_outcomes(questions: object, baseline: object, *alternatives: object) -> dict:
    """Compare each alternative to the baseline and all runs on their common successes."""
    if not alternatives:
        raise LibraryError("Provide at least two configurations")
    fingerprint = roster_hash(questions)
    roster = {row["id"]: row["question"] for row in questions}
    fields = {"configuration", "tokenizer", "roster_sha256", "records"}
    runs, summaries = {}, {}
    for run in (baseline, *alternatives):
        if not isinstance(run, dict) or run.keys() != fields:
            raise LibraryError("Expected configuration, tokenizer, roster_sha256 and records")
        name = label(run["configuration"])
        if name in runs or run["roster_sha256"] != fingerprint:
            raise LibraryError("Duplicate configuration or mismatched roster")
        rows = _records(run["records"], roster)
        runs[name] = rows
        summaries[name] = _summary(rows, len(roster), label(run["tokenizer"]))

    first = next(iter(runs))
    names = sorted(runs)
    by_case = {}
    patterns = Counter()
    for key in sorted(roster):
        outcomes = {
            name: runs[name][key]["outcome"] if key in runs[name] else "omitted" for name in names
        }
        by_case[key] = outcomes
        passed_by = tuple(name for name, outcome in outcomes.items() if outcome == "passed")
        patterns[passed_by] += 1
    return {
        "roster_sha256": fingerprint,
        "baseline": first,
        "total": len(roster),
        "recorded_by_all": sum("omitted" not in outcomes.values() for outcomes in by_case.values()),
        "runs": summaries,
        "by_case": by_case,
        "pass_patterns": [
            {"passed_by": list(names), "count": n} for names, n in sorted(patterns.items())
        ],
        "pairs": {
            name: _shared({first: runs[first], name: rows}, summaries)
            for name, rows in runs.items()
            if name != first
        },
        "common": _shared(runs, summaries),
    }


def _handle(args):
    return compare_outcomes(
        read_json(args.questions),
        read_json(args.baseline),
        *(read_json(path) for path in args.alternatives),
    )


def register(commands):
    description = "Compare already graded runs on a common question roster"
    sub = commands.add_parser("compare-outcomes", help=description, description=description)
    sub.add_argument("questions", type=Path)
    sub.add_argument("baseline", type=Path)
    sub.add_argument("alternatives", type=Path, nargs="+")
    sub.set_defaults(handler=_handle)
