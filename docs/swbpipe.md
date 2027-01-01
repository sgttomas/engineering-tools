# Practice SWBPIPE change proposals

The kit teaches two decisions on invented straight pipes and supports. A
controller inspects a target, then proposes a change, asks for a missing
unit or stops at a constraint. Python 3.11 or newer is sufficient. The
examples run offline without SWBPIPE, a model, or any third-party package.

## Run the lessons

From this checkout, choose unused paths outside the source tree.

```sh
python3 -m englib swbpipe-kit prepare ../pipe-lessons
python3 -m englib corpus ../pipe-lessons/inventory.json ../pipe-training.json \
  --manual guide --operations operations --interactions lessons
python3 -m englib swbpipe-kit tasks
python3 -m englib swbpipe-kit inspect hill1 S92
```

`prepare` creates a pinned, training-only inventory of a short guide to
the kit's actions, declarations citing that guide, and five demonstrations.
The guide describes these exercises. The [corpus builder](corpus.md) produces
ten next-action examples using the initial observation and prior steps.
`swbpipe-kit training` prints the teaching records for inspection, including
the simulator's reset data. `verified` means the rehearsal replayed to the
authored stop and observation. It conveys no SWBPIPE execution or engineering
review.

`tasks` supplies five separate evaluation IDs and initial observations.
`inspect ID TARGET` returns what the corresponding first action would reveal.
Use just the observations as model input. The controller must include both
actions when submitting an attempt.

| Action | Required arguments besides `op` | Decision in this kit |
| --- | --- | --- |
| `inspect` | `target` | First step. Read the named element or support. |
| `split_pipe_run` | `target`, `from_node`, `offset`, `unit` | Preserve the request's start node and distance. Require `mm` and a distance strictly inside the straight pipe. |
| `remove_object` | `target` | Propose removal of the specified unprotected support. |
| `clarify` | `field` | Ask for `unit` when absent. Never infer it from the model. |
| `refuse` | `reason` | Stop for `protected` or for `outside_pipe`, including either endpoint. |

The first, fourth and fifth actions are kit controls. The two edit names
come from the published change vocabulary. The inspection rule and the
constraints above are local practice rules. They cover no other geometry,
unit conversion, support analysis or dependent model references.

### Score a controller

In Python, a controller can take observations one step at a time. This
example deliberately submits an incomplete attempt.

```python
from englib import swbpipe

case = swbpipe.tasks()[0]
session = swbpipe.start(case["id"])
inspect = {"op": "inspect", "target": session.observation["target"]}
observation, status = session.step(inspect)
print(observation, status)
print(swbpipe.score([{"id": case["id"], "actions": [inspect]}]))
```

For the CLI put an array of `{"id": "...", "actions": [...]}` records in
a local JSON file and run `python3 -m englib swbpipe-kit score ATTEMPTS.json`.
Only exact action sequences, terminal observations and statuses pass. The
score reports aggregate counts. Missing attempts count toward the total.
Duplicate IDs and training IDs are rejected. A wrong unit, altered value,
skipped inspection or trailing action earns no credit.

The two sets have disjoint IDs, targets and nodes. The scoring keys are
in the public example code and kept out of the training export and candidate
input. Use separate, inaccessible cases for a blind study. Five practice cases
cannot establish general ability or safety.

## Use a local installation through a trusted adapter

The exchange targets the public development revision
`40e6e03a9c4020eff41e9f675113deb42d827d4f`. Its
[README](https://github.com/sgttomas/SWBPIPE/blob/40e6e03a9c4020eff41e9f675113deb42d827d4f/README.md)
records that development on that line stopped for a rebuild and describes
known numerical and quantity-edit defects. The
[user guide](https://github.com/sgttomas/SWBPIPE/blob/40e6e03a9c4020eff41e9f675113deb42d827d4f/docs/user_guide/index.md)
describes the desktop review workflow. Check the actual installation's
contract before connecting it. The kit never launches that application,
applies a change, executes a solver, or trains a model.

Create a local request file. This runnable example takes the first lesson
and uses an invented model hash for a file-format check.

```sh
python3 - <<'PY'
from pathlib import Path
from englib import swbpipe
from englib.output import write_json

lesson = swbpipe.training()["examples"][0]
write_json(Path("../pipe-request.json"), {
    "task": lesson["task"],
    "actions": [s["action"] for s in lesson["episode"]["steps"]],
    "model_hash": "sha256:" + "7" * 64,
})
PY
python3 -m englib swbpipe-kit proposal ../pipe-request.json ../change.json
```

For real integration an installation-specific, trusted adapter must supply
the current model's backend hash (`sha256:` and 64 lowercase hex digits),
the inspected target state and the request. The kit trusts that input.
Preserve the task's exact fields, as shown by `training`. An `Element`
uses `target`, `from_node`, `to_node`, `length_mm`, `offset` and `unit`
(`"mm"` or `null`). A `Support` uses `target`, `node` and a boolean
`protected`. Both include `type`. Only a completed, matching rehearsal
yields a change.

1. `swbpipe.proposal(request)` or the proposal command emits one
   [OperationChange](https://github.com/sgttomas/SWBPIPE/blob/40e6e03a9c4020eff41e9f675113deb42d827d4f/schemas/model_operation.schema.json)
   fragment under the schema's `$defs`. A split targets an `Element` and
   carries a length quantity and a start `Node` reference. Removal targets
   a `Support` and carries an empty reference list. These payload conventions
   belong to the kit. The change ID fingerprints the entire request.
2. Your adapter must check the mapping against the installed implementation,
   identify the actual model, bind the correct before-state and references,
   and construct the installation's complete proposed operation. A fragment
   by itself is insufficient for desktop import. Preserve `change_id`,
   use `op-` followed by that ID as `operation_id`, and use `modify` for
   a split or `delete` for removal. Carry the original model hash and
   `rfc8785_jcs` canonicalization. Use only a supported `validate_only`
   route. Stop if the installation cannot represent this mapping.
3. Save the installation's
   [operation outcome](https://github.com/sgttomas/SWBPIPE/blob/40e6e03a9c4020eff41e9f675113deb42d827d4f/schemas/operation_outcome.schema.json)
   separately. Provide an independently reviewed expected array of
   `DiffPreviewRow` objects, with all eight string fields from that schema.
   Keep it outside model inputs. Run
   `python3 -m englib swbpipe-kit check REQUEST.json OUTCOME.json PREVIEW.json`
   or call `swbpipe.check(request, outcome, expected_preview)`.

The comparison accepts a narrow 0.1.0 validation receipt with matching
identifiers, target, claimed and backend hashes, passed checks, an exact
preview including a changed target with matching change kind and a field
path, no diagnostics, no application and
no approval claims. Other outputs require investigation. The comparison
cannot authenticate a receipt or establish that the adapter, model hash,
inspected state or expected preview is correct. Keep all files private.

`python3 -B -m unittest tests.test_swbpipe -v` checks the simulator, files
and receipt comparisons with invented data. No live integration is claimed.
