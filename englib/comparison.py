"""Compare two held-out runs and measure synchronous local inference calls."""

from __future__ import annotations

import inspect
import json
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from .dataset import _checked
from .inventory import label, read_json
from .library import load
from .model import LibraryError, Source
from .scoring import score

_USAGE = {"latency_ms", "input_tokens", "output_tokens"}
_LIMITS = {"cold_ms", "warm_p95_ms", "peak_rss_bytes"}


def roster_hash(questions: object) -> str:
    """Fingerprint just the candidate-facing question IDs and exact text."""
    if not isinstance(questions, list) or not questions:
        raise LibraryError("Expected a nonempty question roster")
    roster = {}
    for row in questions:
        if not isinstance(row, dict) or row.keys() != {"id", "question"}:
            raise LibraryError("Public questions require only id and question")
        key = label(row["id"])
        if key in roster:
            raise LibraryError("Duplicate question ID")
        roster[key] = label(row["question"])
    data = json.dumps(roster, sort_keys=True, separators=(",", ":")).encode("ascii")
    return sha256(data).hexdigest()


def _validate_metric(name: str, value: object) -> None:
    if name.endswith("_ms"):
        # Keep even the sum of two timings finite when computing the median.
        if type(value) not in (int, float) or not 0 <= value <= sys.float_info.max / 2:
            raise LibraryError("Expected finite nonnegative milliseconds")
    elif type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise LibraryError("Expected a nonnegative 64-bit integer count")


def _p95(values: list) -> int | float:
    # Nearest rank, with an integer index even for large samples.
    return sorted(values)[len(values) - len(values) // 20 - 1]


def _usage(samples: list[dict]) -> dict:
    timings = [row["latency_ms"] for row in samples]
    return {
        "measured": len(samples),
        "median_ms": median(timings) if timings else None,
        "p95_ms": _p95(timings) if timings else None,
        "input_tokens": sum(row["input_tokens"] for row in samples) if samples else None,
        "output_tokens": sum(row["output_tokens"] for row in samples) if samples else None,
    }


def _run(run: object, fingerprint: str, expected: dict) -> tuple[dict, set, dict]:
    if not isinstance(run, dict) or run.keys() != {"configuration", "roster_sha256", "records"}:
        raise LibraryError("Expected configuration, roster_sha256 and records")
    configuration = label(run["configuration"])
    if run["roster_sha256"] != fingerprint:
        raise LibraryError("Run does not match the evaluation question roster")
    if not isinstance(run["records"], list):
        raise LibraryError("Expected a list of run records")

    seen, passed, samples = set(), set(), {}
    counts = dict.fromkeys(("passed", "answer_matches", "citation_matches", "abstained"), 0)
    errors = 0
    for row in run["records"]:
        if not isinstance(row, dict):
            raise LibraryError("Expected a run record")
        key = label(row.get("id"))
        if key not in expected or key in seen:
            raise LibraryError("Unknown or duplicate run question ID")
        seen.add(key)
        if _USAGE.intersection(row):
            if not _USAGE <= row.keys():
                raise LibraryError("Usage requires latency_ms, input_tokens and output_tokens")
            for name in _USAGE:
                _validate_metric(name, row[name])
            samples[key] = row
        prediction = {k: v for k, v in row.items() if k not in _USAGE}
        if prediction.keys() == {"id", "error"} and prediction["error"] is True:
            errors += 1
            continue

        # Individual scores preserve the pairing that aggregate totals would lose.
        result = score([expected[key]], [prediction])
        for name in counts:
            counts[name] += result[name]
        if result["passed"]:
            passed.add(key)
    summary = {
        "configuration": configuration,
        "total": len(expected),
        **counts,
        "wrong": len(seen) - errors - counts["abstained"] - len(passed),
        "errors": errors,
        "omitted": len(expected) - len(seen),
        "usage": _usage(list(samples.values())),
    }
    return summary, passed, samples


def compare_models(
    root: Path,
    sources: tuple[Source, ...],
    questions: object,
    baseline: object,
    candidate: object,
    *,
    seed: str = "0",
) -> dict:
    """Check evaluation evidence once and score both runs on the entire roster."""
    # Use the same partition, pin and evidence checks as dataset.evaluate.
    keys = _checked(root, sources, questions, "evaluation", label(seed))
    fingerprint = roster_hash([{"id": r["id"], "question": r["question"]} for r in keys])
    expected = {r["id"]: {k: v for k, v in r.items() if k != "question"} for r in keys}
    left, left_pass, left_samples = _run(baseline, fingerprint, expected)
    right, right_pass, right_samples = _run(candidate, fingerprint, expected)
    both = left_pass & right_pass
    measured = both & left_samples.keys() & right_samples.keys()
    return {
        "seed": seed,
        "roster_sha256": fingerprint,
        "baseline": left,
        "candidate": right,
        "paired": {
            "total": len(keys),
            "both_passed": len(both),
            "baseline_only": len(left_pass - right_pass),
            "candidate_only": len(right_pass - left_pass),
            "neither_passed": len(keys) - len(left_pass | right_pass),
            "both_passed_usage": {
                "baseline": _usage([left_samples[k] for k in measured]),
                "candidate": _usage([right_samples[k] for k in measured]),
            },
        },
    }


def _peak_rss_bytes() -> int | None:
    if sys.platform not in ("darwin", "linux"):
        return None
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (ImportError, OSError):
        return None
    if rss <= 0:
        return None
    return rss if sys.platform == "darwin" else rss * 1024


def measure(invoke: Callable[[], object], *, configuration: str, warm_calls: int = 5) -> dict:
    """Measure one first call and repeated calls. The adapter must wait for completion."""
    label(configuration)
    if not callable(invoke) or type(warm_calls) is not int or warm_calls < 1:
        raise LibraryError("Provide a callable and a positive integer warm call count")
    timings = []
    for _ in range(warm_calls + 1):
        start = perf_counter_ns()
        try:
            output = invoke()
        except Exception:
            raise LibraryError("Local inference call failed") from None
        elapsed = perf_counter_ns() - start
        if inspect.iscoroutine(output):
            output.close()
            raise LibraryError("Wait for inference to finish before returning")
        if (
            inspect.isawaitable(output)
            or inspect.isasyncgen(output)
            or isinstance(output, (Iterator, Future))
        ):
            raise LibraryError("Wait for inference to finish before returning")
        del output
        timings.append(elapsed / 1_000_000)
    return {
        "configuration": configuration,
        "cold_ms": timings[0],
        "warm_ms": timings[1:],
        "peak_rss_bytes": _peak_rss_bytes(),
    }


def profile(measurements: object, *, budgets: object = None) -> dict:
    """Summarize a measured run and test only explicit, inclusive upper limits."""
    if not isinstance(measurements, dict) or measurements.keys() != {
        "configuration",
        "cold_ms",
        "warm_ms",
        "peak_rss_bytes",
    }:
        raise LibraryError("Expected one complete profile record")
    configuration = label(measurements["configuration"])
    cold, warm = measurements["cold_ms"], measurements["warm_ms"]
    peak = measurements["peak_rss_bytes"]
    _validate_metric("cold_ms", cold)
    if not isinstance(warm, list) or not warm:
        raise LibraryError("Expected one or more warm measurements")
    for value in warm:
        _validate_metric("warm_ms", value)
    if peak is not None:
        _validate_metric("peak_rss_bytes", peak)
        if peak == 0:
            raise LibraryError("Report unavailable peak memory as null")
    result = {
        "configuration": configuration,
        "cold_ms": cold,
        "warm_calls": len(warm),
        "warm_median_ms": median(warm),
        "warm_p95_ms": _p95(warm),
        "peak_rss_bytes": peak,
    }
    checks = {}
    if budgets is not None:
        if not isinstance(budgets, dict) or not budgets or budgets.keys() - _LIMITS:
            raise LibraryError("Expected one or more supported profile limits")
        for metric, limit in budgets.items():
            _validate_metric(metric, limit)
            actual = result[metric]
            checks[metric] = {"limit": limit, "within": None if actual is None else actual <= limit}
    return {**result, "checks": checks}


def _handle(args):
    if args.command == "roster-hash":
        questions = read_json(args.questions)
        return {"roster_sha256": roster_hash(questions), "total": len(questions)}
    if args.command == "profile":
        budgets = read_json(args.budgets) if args.budgets else None
        if args.budgets and budgets is None:
            raise LibraryError("Expected a limits object")
        return profile(read_json(args.measurements), budgets=budgets)
    return compare_models(
        args.inventory.parent,
        load(args.inventory),
        read_json(args.questions),
        read_json(args.baseline),
        read_json(args.candidate),
        seed=args.seed,
    )


def register(commands):
    for name, description, files in (
        ("roster-hash", "Fingerprint a public question roster", ("questions",)),
        (
            "compare-models",
            "Score two runs against one pinned evaluation key",
            ("inventory", "questions", "baseline", "candidate"),
        ),
        ("profile", "Summarize measured local inference calls", ("measurements",)),
    ):
        sub = commands.add_parser(name, help=description, description=description)
        for field in files:
            sub.add_argument(field, type=Path)
        if name == "compare-models":
            sub.add_argument("--seed", default="0", help="Use the same seed across a study")
        if name == "profile":
            sub.add_argument("--budgets", type=Path, help="JSON file of inclusive upper limits")
        sub.set_defaults(handler=_handle)
