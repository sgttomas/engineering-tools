"""Bounded, observable interactions with a trusted local application adapter."""

from __future__ import annotations

import math
import sys
from argparse import ArgumentTypeError
from collections import Counter
from pathlib import Path
from typing import Protocol

from .inventory import label, read_json
from .model import LibraryError

_GOALS = ("completed", "clarification", "refused")


class Adapter(Protocol):
    """Use a dedicated instance while an episode is active."""

    def reset(self, task: dict) -> dict:
        """Clear prior state, validate the task and return the first observation."""
        ...

    def step(self, action: dict) -> tuple[dict, str]:
        """Return an observation and active, completed, clarification, refused or failed."""
        ...


def _snapshot(value, depth=0):
    """Validate JSON types and detach observations from mutable adapter state."""
    if depth > 64:
        raise LibraryError("Operator input is nested too deeply")
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _snapshot(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_snapshot(item, depth + 1) for item in value]
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise LibraryError("Expected finite JSON data")


def _object(value: object, fields: set[str] | None = None) -> dict:
    if not isinstance(value, dict) or (fields is not None and value.keys() != fields):
        raise LibraryError("Unexpected or missing operator fields")
    return value


def _actions(values: object) -> list:
    if not isinstance(values, list):
        raise LibraryError("Expected an array of actions")
    for action in values:
        label(_object(action).get("op"))
    return _snapshot(values)


def validate_task(task: object) -> dict:
    """Copy a generic JSON task. The adapter still validates its specific fields."""
    return _snapshot(_object(task))


def validate_trace(trace: object) -> dict:
    """Check the structure of a finished demonstration, without certifying its content."""
    data = _object(trace, {"initial", "steps", "status", "unused_actions"})
    _object(data["initial"])
    steps = data["steps"]
    if (
        data["status"] not in _GOALS
        or type(data["unused_actions"]) is not int
        or data["unused_actions"] != 0
        or not isinstance(steps, list)
        or not 1 <= len(steps) <= 128
    ):
        raise LibraryError("Expected a finished operator demonstration")
    for index, step in enumerate(steps):
        _object(step, {"action", "observation", "status"})
        _object(step["observation"])
        label(_object(step["action"]).get("op"))
        if step["status"] != (data["status"] if index == len(steps) - 1 else "active"):
            raise LibraryError("Invalid status in demonstration")
    return _snapshot(data)


def _budget(max_steps: int) -> None:
    if type(max_steps) is not int or not 1 <= max_steps <= 128:
        raise LibraryError("Step budget must be an integer from 1 to 128")


class Episode:
    """Give a controller one observation at a time without providing the answer key."""

    def __init__(self, adapter: Adapter, task: dict, *, max_steps: int = 16) -> None:
        _budget(max_steps)
        self._adapter = adapter
        self._limit = max_steps
        self._initial = _snapshot(_object(adapter.reset(validate_task(task))))
        self._steps: list[dict] = []
        self._status = "active"

    @property
    def status(self) -> str:
        return self._status

    @property
    def observation(self) -> dict:
        return _snapshot(self._steps[-1]["observation"] if self._steps else self._initial)

    def step(self, action: dict) -> tuple[dict, str]:
        if self.status != "active":
            raise LibraryError("Episode has ended")
        command = _actions([action])[0]
        # An adapter may have changed state before an error. Never retry that episode.
        self._status = "failed"
        observation, status = self._adapter.step(_snapshot(command))
        if status not in ("active", "failed", *_GOALS):
            raise LibraryError("Invalid adapter status")
        if status == "active" and len(self._steps) + 1 == self._limit:
            status = "limit"
        self._steps.append(
            {"action": command, "observation": _snapshot(_object(observation)), "status": status}
        )
        self._status = status
        return self.observation, status

    def trace(self) -> dict:
        return {
            "initial": _snapshot(self._initial),
            "steps": _snapshot(self._steps),
            "status": self.status,
            "unused_actions": 0,
        }


def run_episode(adapter: Adapter, task: dict, actions: list, *, max_steps: int = 16) -> dict:
    """Replay actions in order. Never execute a command after a terminal response."""
    commands = _actions(actions)
    episode = Episode(adapter, task, max_steps=max_steps)
    for action in commands:
        if episode.status != "active":
            break
        episode.step(action)
    trace = episode.trace()
    trace["unused_actions"] = len(commands) - len(trace["steps"])
    if trace["status"] == "active":
        trace["status"] = "incomplete"
    elif trace["unused_actions"] and trace["status"] in _GOALS:
        trace["status"] = "trailing"
    return trace


def _same(left, right) -> bool:
    # JSON numbers may use either spelling. Booleans are distinct from 0 and 1.
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def _index(rows: object, fields: set[str]) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise LibraryError("Expected an array of operator records")
    index = {}
    for row in rows:
        key = label(_object(row, fields)["id"])
        if key in index:
            raise LibraryError("Repeated operator ID")
        index[key] = row
    return index


def evaluate(adapter: Adapter, cases: list, attempts: list, *, max_steps: int = 16) -> dict:
    """Replay submissions against private cases. Report only aggregate counts."""
    _budget(max_steps)
    references = _index(cases, {"id", "task", "expected"})
    submissions = _index(attempts, {"id", "actions"})
    if not references or submissions.keys() - references.keys():
        raise LibraryError("Expected cases and only known attempt IDs")
    passed = action_matches = observation_matches = status_matches = 0
    outcomes = Counter()
    for key, row in references.items():
        task = validate_task(row["task"])
        expected = _object(row["expected"], {"actions", "status", "observation"})
        actions = _actions(expected["actions"])
        target = _snapshot(_object(expected["observation"]))
        if expected["status"] not in _GOALS or not 1 <= len(actions) <= max_steps:
            raise LibraryError("Invalid operator goal or reference length")
        if key not in submissions:
            # Validate the task even when no actions were submitted.
            _snapshot(_object(adapter.reset(task)))
            continue
        trace = run_episode(adapter, task, submissions[key]["actions"], max_steps=max_steps)
        outcomes[trace["status"]] += 1
        steps = trace["steps"]
        actions_ok = not trace["unused_actions"] and _same([s["action"] for s in steps], actions)
        result_ok = bool(steps) and _same(steps[-1]["observation"], target)
        status_ok = trace["status"] == expected["status"]
        action_matches += actions_ok
        observation_matches += result_ok
        status_matches += status_ok
        passed += actions_ok and result_ok and status_ok
    return {
        "total": len(references),
        "omitted": len(references) - len(submissions),
        "passed": passed,
        "action_matches": action_matches,
        "observation_matches": observation_matches,
        "status_matches": status_matches,
        "outcomes": dict(outcomes),
    }


_INPUTS = {"force_N", "stiffness_N_per_mm", "limit_mm"}
_ARGUMENTS = {
    "clarify": {"fields"},
    "set_spring": {"stiffness_N_per_mm"},
    "apply": {"force_N"},
    "solve": set(),
    "report": {"displacement_mm"},
    "refuse": {"reason"},
}


def _quantity(name: str, value: object) -> float:
    if type(value) not in (int, float) or not 0 <= value <= sys.float_info.max:
        raise LibraryError("Expected a finite nonnegative spring quantity")
    if float(value) != value:
        raise LibraryError("Spring input exceeds numerical precision")
    if name == "stiffness_N_per_mm" and not value:
        raise LibraryError("Stiffness must be positive")
    return float(value)


class SpringAdapter:
    """Synthetic static displacement exercise. All quantities carry units in their names."""

    def reset(self, task: dict) -> dict:
        if not _object(task).keys() <= _INPUTS:
            raise LibraryError("Unknown spring task field")
        self.given = {name: _quantity(name, value) for name, value in task.items()}
        self.missing = sorted(_INPUTS - task.keys())
        self.phase = "clarify" if self.missing else "set_spring"
        self.result = {}
        return {"given": self.given, "missing": self.missing}

    def step(self, action: dict) -> tuple[dict, str]:
        op = label(_object(action).get("op"))
        if op not in _ARGUMENTS:
            raise LibraryError("Unknown spring operation")
        _object(action, {"op"} | _ARGUMENTS[op])
        if op != self.phase:
            self.phase = "ended"
            return {"error": "unexpected_operation"}, "failed"
        self.phase = "ended"
        if op == "clarify":
            if action["fields"] != self.missing:
                return {"error": "incorrect_fields"}, "failed"
            return {"required": self.missing}, "clarification"
        if op in ("set_spring", "apply"):
            name = "force_N" if op == "apply" else "stiffness_N_per_mm"
            if _quantity(name, action[name]) != self.given[name]:
                return {"error": "incorrect_input"}, "failed"
            self.phase = "solve" if op == "apply" else "apply"
            return {name: self.given[name]}, "active"
        if op == "solve":
            displacement = self.given["force_N"] / self.given["stiffness_N_per_mm"]
            if not math.isfinite(displacement) or (not displacement and self.given["force_N"]):
                return {"error": "out_of_range"}, "failed"
            within = displacement <= self.given["limit_mm"]
            self.result = {"displacement_mm": displacement, "within_limit": within}
            self.phase = "report" if within else "refuse"
            return self.result, "active"
        if op == "refuse":
            if action["reason"] != "limit_exceeded":
                return {"error": "incorrect_reason"}, "failed"
            return self.result | {"reason": "limit_exceeded"}, "refused"
        reported = _quantity("displacement_mm", action["displacement_mm"])
        if reported != self.result["displacement_mm"]:
            return {"error": "incorrect_displacement"}, "failed"
        return self.result, "completed"


def run(args) -> dict:
    adapter = SpringAdapter()
    if args.command == "operator-run":
        return run_episode(
            adapter, read_json(args.task), read_json(args.actions), max_steps=args.max_steps
        )
    return evaluate(
        adapter, read_json(args.cases), read_json(args.attempts), max_steps=args.max_steps
    )


def _step_count(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ArgumentTypeError("Expected an integer step budget") from None


def register(commands) -> None:
    for name, description, paths in (
        ("operator-run", "Replay a synthetic spring interaction", ("task", "actions")),
        ("operator-eval", "Score spring interactions against private cases", ("cases", "attempts")),
    ):
        sub = commands.add_parser(name, help=description, description=description)
        for path in paths:
            sub.add_argument(path, type=Path)
        sub.add_argument(
            "--max-steps", type=_step_count, default=16, help="Action budget from 1 to 128"
        )
        sub.set_defaults(handler=run)
