# Build an application training corpus

`englib corpus` turns approved demonstrations into examples for predicting
the next action. Each target points to the recorded step, the caller's
operation declaration and an exact passage in a selected manual.

Try the synthetic application kit with Python 3.11 or later. From the
checkout, choose two new paths under an existing private directory.

```sh
python3 -m englib swbpipe-kit prepare "$HOME/kit-inputs"
python3 -m englib corpus "$HOME/kit-inputs/inventory.json" "$HOME/kit-training.json" \
  --manual guide --operations operations --interactions lessons --seed 0
```

The command prints counts of five passages, five operation declarations and
ten examples. The private JSON file holds the training data. The three
options take [inventory source IDs](inventory.md). Repeat `--manual` to
include more manuals. In Python, call `englib.corpus.build` with the inventory
path and keyword arguments `manuals=["guide"]`, `operations="operations"`
and `interactions="lessons"` to get the same corpus in memory.

## Build the inputs for an invented case

Run this from the checkout with Python 3.11 or later. Everything is temporary.
The synthetic spring adapter asks for a missing limit. The script checks
its response before marking the demonstration verified.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.cli import main
from englib.inventory import parse_inventory, pin, read_json, to_inventory
from englib.library import citation
from englib.operator import SpringAdapter, run_episode
from englib.output import write_json

with TemporaryDirectory() as folder:
    root = Path(folder)
    def source(key, path):
        return dict(id=key, revision="1", family="spring", path=path, uses=["training"])

    text = "Use clarify with the list of missing fields."
    (root / "guide.txt").write_text(text, encoding="utf-8")
    rows = [source("guide", "guide.txt")]
    guide, = pin(root, parse_inventory(dict(version=1, sources=rows)))
    app = dict(application="Synthetic spring", version="1")
    operation = dict(op="clarify", parameters={"fields": "array"},
                     text=text, citation=citation(guide, "line:1"))
    write_json(root / "controls.json", dict(**app, operations=[operation]))

    task = {"force_N": 9, "stiffness_N_per_mm": 3}
    action = {"op": "clarify", "fields": ["limit_mm"]}
    episode = run_episode(SpringAdapter(), task, [action])
    assert episode["status"] == "clarification"
    assert episode["steps"][0]["observation"] == {"required": ["limit_mm"]}
    demo = dict(id="missing-limit", verified=True, task=task, episode=episode)
    write_json(root / "demos.json", dict(**app, examples=[demo]))

    rows.extend([source("controls", "controls.json"), source("demos", "demos.json")])
    inventory = root / "pinned.json"
    write_json(inventory, to_inventory(pin(root, parse_inventory(dict(version=1, sources=rows)))))
    output = root / "corpus.json"
    result = main(["corpus", str(inventory), str(output), "--manual", "guide",
                   "--operations", "controls", "--interactions", "demos"])
    assert result == 0
    print(read_json(output)["examples"][0]["target"])
PY
```

Expect one passage, one operation and one example. The target is
`{"op": "clarify", "fields": ["limit_mm"]}`. Change `verified=True` to
`verified=False` to see the command refuse the batch.

## Prepare your own inputs

Keep originals and outputs outside the checkout. Use one [split and seed](datasets.md)
for the study. Declare related manuals, controls and demonstrations in the
inventory. Every selected file must be pinned, local and assigned to training.
Search permission is independent. Selection includes **all** readable passages
of each manual. Use only files approved in full. Standard text readers need no
dependencies. PDF and Office manuals use the optional inventory readers.

The two structured inputs are UTF-8 JSON objects. Both require the same
`application` and `version` strings identifying the application release.

* The operations file adds a nonempty `operations` array. Each row has a
  unique `op` name, `parameters`, `citation` and `text`. Copy one complete
  manual passage and its citation, including the revision, location and
  fingerprint. Parameter names map to `string`, `integer`, `number`, `boolean`,
  `array` or `object`. Use an empty object for no arguments. Every declared
  parameter is required alongside `op` in the action. Extra fields fail.
  Arrays and objects are checked for their outer type and valid JSON only.
* The interactions file adds a nonempty `examples` array. Each row has a
  distinct `id`, the original `task` object, the full `episode` from
  `englib.operator.run_episode` and `verified` set to the boolean `true`.
  Verify the task, action order, observations and result before setting it.
  A trace must have 1–128 steps, no unused actions and an outcome of
  `completed`, `clarification` or `refused`. Keep trial cases and evaluation
  keys separate. The fields `expected` and `answer_key` are reserved even
  inside tasks and observations.

## Use the result

The output records the application release, training purpose, seed and
inventory permissions for each selected source. It contains located
`passages`, `operations` with a `declared_at` citation, and one supervised
row per step in `examples`. Each row has a demonstration ID with a one-based
step suffix, `input`, `target` and three `citations`. Structured file locations
use JSON Pointer with zero-based array indexes. Supply only `input` as context.
It contains the initial observation and prior steps. The adapter should
include visible instructions in the initial observation. The original task
can contain private simulator state and stays out of the model input.
The target is the next recorded action. The full history repeats in later
examples, so use short demonstrations.

The builder runs no application commands, models or scripts from inputs.
It checks declared types, source bytes and trace structure. A matching
passage cannot establish that an operation means what the caller claims.
The caller remains responsible for application behavior, engineering validity,
permissions and any hidden overlap with held-out material.
