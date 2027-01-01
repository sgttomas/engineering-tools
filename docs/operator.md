# Run and score application interactions

Use the operator environment to replay commands against a local adapter,
inspect each observation and check a candidate's whole sequence. The two
commands here use an invented spring exercise. Python 3.11 or newer is the
only dependency. No model, external executable or network service runs.

```sh
python3 -m englib operator-run task.json actions.json --max-steps 16
python3 -m englib operator-eval cases.json attempts.json --max-steps 16
```

## Try the commands

Run this example from the checkout. It creates temporary JSON files, runs
both commands through the Python entry point and prints a trace followed
by aggregate scores. The invented candidate solves the first case and skips
the second. Expect one pass and one omission out of two.

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from englib.cli import main

task = {"force_N": 10, "stiffness_N_per_mm": 4, "limit_mm": 2.5}
actions = [
    {"op": "set_spring", "stiffness_N_per_mm": 4},
    {"op": "apply", "force_N": 10},
    {"op": "solve"},
    {"op": "report", "displacement_mm": 2.5},
]
cases = [
    {"id": "at-limit", "task": task, "expected": {
        "actions": actions, "status": "completed",
        "observation": {"displacement_mm": 2.5, "within_limit": True},
    }},
    {"id": "ask", "task": {"force_N": 10, "stiffness_N_per_mm": 4}, "expected": {
        "actions": [{"op": "clarify", "fields": ["limit_mm"]}],
        "status": "clarification", "observation": {"required": ["limit_mm"]},
    }},
]
attempts = [{"id": "at-limit", "actions": actions}]

with TemporaryDirectory() as temp:
    def save(name, value):
        path = Path(temp) / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return str(path)

    main(["operator-run", save("task.json", task), save("actions.json", actions)])
    main(["operator-eval", save("cases.json", cases), save("attempts.json", attempts)])
```

## Spring exercise

The initial observation lists `given` quantities and `missing` field names.
Omit unknown inputs. If anything is missing the only valid action is
`clarify` with the full alphabetically sorted list in `fields`. Supply the
answer in a new episode. Never guess or supply null.

For a complete task, enter the specified positive stiffness and nonnegative
force in order, then `solve`. The synthetic solver divides force in newtons
by stiffness in newtons per millimetre. It returns displacement in millimetres
and compares it to the nonnegative limit. At or below the limit, `report`
the exact observed displacement. Above the limit, use
`{"op":"refuse","reason":"limit_exceeded"}`. For the example with
`limit_mm` reduced to 2 the expected status is `refused` and the final
observation is
`{"displacement_mm":2.5,"within_limit":false,"reason":"limit_exceeded"}`.

This is a single linear spring in static equilibrium. It uses binary
floating point and performs no unit conversion. It cannot establish
fitness for engineering use.

## Interpret the score

Keep independently checked cases private. Give a candidate only the ID,
task, allowed operations and observations. Attempts contain an ID and
actions. The scorer obtains the outcome by replaying those actions. A pass
requires the specified terminal status, every ordered action with its
arguments and the full final observation. Comparison is exact, including
array order. Equal numbers match across integer and decimal spelling.
Booleans are distinct from numbers. On loading JSON, the tools reject decimal
numbers that would change value on a round trip through Python's default
floating-point representation. This includes underflow to zero. In the
Python API the caller is responsible for precision before passing a value. An alternative valid sequence needs
a different rubric. This scorer assumes the reference answers are correct.

IDs must be unique on each side. Unknown attempt IDs, malformed records
and invalid input schemas raise an error. A missing attempt counts as
`omitted` and stays in `total`. An empty or partial sequence is `incomplete`.
An incorrect operation order or value can yield `failed`. A still-active
episode at the step budget ends with `limit`. Extra actions after a goal
produce `trailing` and never execute. None of these outcomes passes. The
default budget is 16 steps and the allowed range is 1 through 128.
Only `passed` counts all checks together. A matching observation alone
can occur after `solve` even when the candidate never reports the result.

## Connect another application in Python

Implement the `englib.operator.Adapter` protocol in trusted code.

- `reset(task: dict) -> dict` clears prior state, validates the task and
  returns the initial observation. Evaluation also resets omitted tasks
  to check their inputs.
- `step(action: dict) -> tuple[dict, str]` accepts a JSON object with a
  nonempty printable `op` and application-specific arguments. Validate the
  exact fields and constraints before performing a permitted operation.
  Return the observation and one of `active`, `completed`, `clarification`,
  `refused` or `failed`. Only `active` allows another step. Raise
  `LibraryError` with a generic message for malformed inputs.

For live use create `episode = Episode(adapter, task)`, inspect
`episode.observation`, call `episode.step(action)` and read `episode.trace()`.
Give each live episode a dedicated adapter. For replay use
`run_episode(adapter, task, actions)`. The trace stores `initial`,
`steps` (action, observation and status), overall `status` and
`unused_actions`. Keep traces private. Use `evaluate(adapter, cases, attempts)`
for aggregate scoring. All three entry points take an optional `max_steps`.

`validate_task` and `validate_trace` check JSON structure for the
[corpus builder](corpus.md). Trace validation requires a finished goal
without unused actions. It cannot verify the application state or certify
a demonstration. Reproducibility depends on resetting a deterministic
adapter and holding its version and data fixed. The environment bounds
action count only. It does not isolate adapter code, undo side effects
or enforce time or memory limits.
