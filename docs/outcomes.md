# Which cases support this comparison?

A team is considering a model edit. Does it save output tokens on work
the base model, edit and control can all do successfully? Should the team
adopt it? Here are four invented cases from Models R&D, using one tokenizer.
Each number is the output token count for the attempt.

| Case | Base | Edit | Control |
| --- | ---: | ---: | ---: |
| A | 100 pass | 120 pass | 100 pass |
| B | 100 pass | 120 pass | 100 pass |
| C | 1,000 pass | 10 pass | 90 wrong |
| D | 100 pass | 90 wrong | 100 pass |

## Work it out by hand

1. **Keep every assignment.** Across four cases the runs used 1,300, 340
   and 390 tokens. Base passed four. Edit missed D and control missed C.
   Ask what losing each answer costs, including rework.
2. **Identify the cases behind each claim.** On A, B and C, base used 1,200
   and edit used 250, a saving of 79.2%. On A, B and D, base and control
   both used 300. C accounts for the apparent advantage. Check why a
   ten-token answer passed there.
3. **Match the work to the decision.** Only A and B passed in all three.
   On those cases the totals are 200, 240 and 200. Edit used **20% more**
   than either alternative. If control lacks a measurement for B, both
   cases still passed. Compare costs only on A and report 100, 120 and 100.

Before running a study, agree on the decision, eligible held-out cases,
required configurations, success rule and unacceptable losses. Check the
actual inputs, seeds, prompts, run conditions, grader and token accounting.
The table alone cannot establish those conditions, the cause of a change
or fitness for adoption. If only pairwise summaries survive, retain their
qualified findings and request the records or a rerun for the joint claim.

## Repeat the calculation

Use Engineering Tools v0.3.0 or newer with Python 3.11 or newer.
The example uses invented questions and already
graded outcomes. It runs no model or grader.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from englib.cli import main
from englib.comparison import roster_hash
from englib.output import write_json

questions = [{"id": k, "question": f"Which marker is on sheet {k}?"} for k in "ABCD"]
with TemporaryDirectory() as folder:
    root = Path(folder)
    write_json(root / "questions", questions)
    for name, passed, counts in [
        ("base", "ABCD", [100, 100, 1000, 100]),
        ("edit", "ABC", [120, 120, 10, 90]),
        ("control", "ABD", [100, 100, 90, 100]),
    ]:
        records = [
            q | {"outcome": "passed" if q["id"] in passed else "wrong", "output_tokens": n}
            for q, n in zip(questions, counts, strict=True)
        ]
        write_json(root / name, {
            "configuration": name, "tokenizer": "example-v1",
            "roster_sha256": roster_hash(questions), "records": records,
        })
    files = [str(root / name) for name in ("questions", "base", "edit", "control")]
    raise SystemExit(main(["compare-outcomes", *files]))
PY
```

Try changing the edit counts for A and B to 80 each. The saving now survives
on the common cases, with 160 tokens against 200. The loss of D still matters.

## Use your own graded records

```sh
python3 -m englib compare-outcomes questions.json base.json edit.json control.json
```

In Python call `englib.outcomes.compare_outcomes(questions, baseline, *alternatives)`
with at least one alternative. Use [compare-models](comparison.md) for
two runs that still need exact answer and citation scoring.

- Supply the fixed array of `id` and `question` records used by
  [roster-hash](comparison.md#fix-the-questions-before-comparing-runs).
- Give each run a distinct `configuration`, a `tokenizer` identifying its
  version and counting convention, the assigned `roster_sha256` and a list
  of `records`. Use the ID and exact question from the actual input trace
  for each record. Copying the planned questions cannot verify exposure.
- Each record also requires an `outcome` of `passed`, `wrong`, `abstained`,
  `invalid`, `tool_error` or `infrastructure_error`. A missing record counts
  as an omission. Resolve retries before supplying a run. Changed questions,
  repeated or unknown IDs and mismatched rosters stop the comparison.
- Include `output_tokens` as an integer from 0 through 2⁶³ − 1 when measured.
  Omit the field when unknown. Keep the report private. It contains every
  assigned case ID, configuration label and outcome.

## Read the report

`total` is the full roster. `recorded_by_all` includes error records.
Check `by_case` for each configuration's outcome on every assigned ID,
including omissions. Equal pass counts can hide a lost safety check and a
gained formatting check. Retain the graded records and input traces to
investigate individual costs, judgments and the consequences of a loss.

`runs` keeps outcomes separate and sums observed tokens across all recorded
attempts, including unsuccessful ones. `missing_measurements` counts recorded
attempts without usage. With no measurements the sum is null. The
`pass_patterns` counts include cases passed by nobody.

`pairs` compares the first run with each alternative. `common` uses every
run. Each gives the successful IDs, the subset measured by all participants,
and each participant's missing count among the shared successes. A single
case missing usage in two runs is excluded once. Token totals and differences
use exactly the measured IDs. Positive differences mean more tokens than
the baseline. Empty measured sets or differing tokenizer labels give null
totals and differences for that comparison. Matching labels alone cannot
prove comparable measurements.
