# Check several teachers against training evidence

Use `teachers` to prepare a batch of questions for local models and check
their replies. Use `preferences` on the same replies to compare an exact
answer with a genuine competing answer for the same question. The commands
run offline with Python 3.11 and the standard library. Optional document
formats need their usual [readers](../README.md). Neither command runs a
model or trains one.

## Try a batch

Run this example from the checkout. The invented adapters quote different
revisions of the manual. The question asks for revision B.

```sh
work=$(mktemp -d)
python3 -m englib teachers examples/inventory.json examples/training.json \
  --teacher recent --teacher earlier --output "$work/tasks.json"

python3 - "$work" <<'PY'
import sys
from pathlib import Path
from englib.inventory import read_json
from englib.library import citation, load
from englib.output import write_json

work = Path(sys.argv[1])
a, b, *_ = load(Path("examples/inventory.json"))
answers = {
    "recent": (b, "The panel label is Violet."),
    "earlier": (a, "The panel label is Indigo."),
}
responses = []
for task in read_json(work / "tasks.json"):
    source, answer = answers[task["teacher"]]
    responses.append(dict(task, answer=answer, citations=[citation(source, "line:2")]))
write_json(work / "responses.json", responses)
PY

python3 -m englib teachers examples/inventory.json examples/training.json \
  --teacher recent --teacher earlier --responses "$work/responses.json"
python3 -m englib preferences examples/inventory.json examples/training.json \
  "$work/responses.json" --teacher recent --teacher earlier
```

Expect one accepted example and one pair. The chosen reply cites B. The
rejected reply quotes A correctly but answers the wrong revision. The two
invented JSON files stay in `$work`. For your own collection, choose a
private directory outside the checkout. Omit `--output` to print JSON.
With `--output`, choose a new file and expect a count summary on stdout.

## Supply a complete batch

Use a pinned inventory and [training questions](datasets.md). Repeat
`--teacher NAME` once for each distinct model or configuration. Use the
same roster, inventory, ordered questions and `--seed` (default `0`) for all
commands. The tool verifies every training key against its original bytes
before releasing any requests. Development and evaluation sources are
excluded from evidence checks.

Each request contains only `teacher`, `id`, `question` and `task_sha256`.
The fingerprint binds the request to the normalized inventory, seed, roster
and ordered question IDs and text. It excludes the hidden answers and
their citations. Keep the key private. Provide models with only the
evidence they may use for training. A general search interface could
expose held-out evidence even when these commands would exclude it.

Return a JSON array with exactly one record per request, in any order.
Copy all four fields unchanged and add one of these combinations.

| Extra fields | Meaning |
| --- | --- |
| `answer` and `citations` | Nonblank answer string and a list of complete [citations](datasets.md) |
| `"answer": null, "citations": []` | Explicit abstention |
| `"failure": "failed"` | Execution failed |
| `"failure": "invalid"` | Adapter could not produce a valid response |

Missing, duplicate, unexpected or mismatched records abort the offline
batch. Never substitute exception text for an answer. A fingerprint checks
batch consistency. It cannot authenticate the model, establish the origin
of a reply or detect a question that accidentally gives away its answer.

## Interpret the results

Both commands report `counts` and one `outcomes` entry per attempt. The
scorer compares exact text and the complete citation set with the checked
training key. The resulting statuses have these meanings.

| Status | Selection |
| --- | --- |
| `accepted` | Exact answer and citations. `teachers` emits one record in `examples` per successful question, even if several teachers agree. |
| `rejected` | The answer or citations differ from the key, but the answer matches an entire passage at every cited location in the training partition. |
| `unsupported` | Missing, unverified or ineligible evidence. No answer text is exported. |
| `abstained`, `failed`, `invalid` | Counted separately. Excluded from examples and pairs. |

`preferences` emits `pairs` with `id`, `question`, `chosen` and `rejected`.
Both sides carry the original teacher name, answer and citations. Each
accepted attempt pairs with each verified rejection for that question.
A citation mismatch alone can distinguish two replies. Teacher agreement,
an unsupported guess or a failed call cannot create a preference. With
no qualifying comparison the pair list is empty. Confirm the question
and the intended distinction yourself before training. Exact matches do
not establish engineering correctness.

## Use Python adapters

```python
from pathlib import Path
from englib.inventory import read_json
from englib.library import load
from englib.teachers import coordinate

root = Path("examples")
report = coordinate(
    root, load(root / "inventory.json"), read_json(root / "training.json"),
    {
        "abstaining": lambda task: dict(task, answer=None, citations=[]),
        "unavailable": lambda task: dict(task, failure="failed"),
    },
)
assert not report["pairs"]
```

Replace the example callables with trusted local adapters. Each takes a
fresh request dictionary and returns one response as above. The coordinator
calls them sequentially, counts exceptions as failures, marks malformed or
mislabelled replies invalid and rechecks the training keys after the calls.
Adapters run with your Python process's permissions. Control access and
timeouts in the adapters. For offline preparation use
`tasks(root, sources, questions, names)`, then
`assemble(root, sources, questions, names, responses)`. All three functions
accept `seed=`. Both `coordinate` and `assemble` return counts, outcomes,
examples and pairs in memory.
