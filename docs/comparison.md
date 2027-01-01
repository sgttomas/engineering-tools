# Compare held-out runs and profile a local deployment

Use the standard library with Python 3.11 or newer. The comparison scores saved
predictions. Profiling times a Python function you explicitly supply. Neither
CLI command loads a model, runs a shell command or connects to a service.

## Fix the questions before comparing runs

Prepare the [pinned inventory, evaluation key and split seed](datasets.md).
Give each deployment the same candidate question file containing a JSON array
of exactly `id` and `question` per row. Keep the private key and any unapproved
evidence out of reach of the deployments. The `synthetic` command produces
separate candidate and private files for practice.

```sh
englib roster-hash candidate/questions.json
englib compare-models inventory.json private/evaluation.json baseline.json candidate.json --seed 0
```

Run `roster-hash` on the actual input to each deployment. Its `roster_sha256`
covers exact ID and question text, independent of row order. In Python use
`englib.comparison.roster_hash(questions)`. Duplicate IDs and extra fields,
including answers, fail this step. The comparison checks the two declared
fingerprints against the private key. A declaration alone cannot prove what
each model saw.

Each run is a JSON object with three fields.

- `configuration` identifies the deployment. Keep a private recipe under that
  label with the model revision, runtime, prompt, decoding settings and seed,
  retrieval permissions, tokenizer, hardware and workload order.
- `roster_sha256` is the fingerprint of the full candidate input, including
  questions for which the deployment returned nothing.
- `records` is an array of [score submissions](datasets.md#score-a-held-out-test)
  or explicit failed calls such as `{"id":"q3","error":true}`. For an
  abstention use `{"id":"q4","answer":null,"citations":[]}`. An absent ID
  counts as an omission. Unknown or repeated IDs invalidate the run.

Any record may also have all three measurements `latency_ms`, `input_tokens`
and `output_tokens`. Use nonnegative elapsed milliseconds and nonnegative
integer counts. Omit the three fields together when unavailable. The report
sums measured tokens and shows median and nearest-rank 95th percentile
latency. `measured` gives the sample count. With no samples, the costs are null.

Each model's totals include the entire roster. A pass requires both the exact
answer and the full citation set, after rechecking pinned evaluation evidence.
The `paired` section counts passes by both, either alone and neither.
`both_passed_usage` compares only questions where both passed and supplied all
measurements. Read this subset alongside the total pass counts. A model can
appear fast by skipping the hardest questions. Token counts depend on the
tokenizer. The report prints configuration labels, the split seed and roster
fingerprint, so keep it private.

Each report describes one pair and omits the contributing IDs. Equal counts
in two reports may describe different questions. For comparisons across
configurations, keep the graded records and use [compare-outcomes](outcomes.md).
It accepts results from independent graders. It cannot recover case membership
from these summary reports.

### Try the sample comparison

From the checkout, run this example using the invented test sheet. One
deployment abstains and the other supplies a valid prediction. The expected
`candidate_only` count is one.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from englib.cli import main
from englib.comparison import roster_hash
from englib.inventory import read_json
from englib.output import write_json

public = [{"id": "marker", "question": "Which marker is recorded for run One?"}]
digest = roster_hash(public)
with TemporaryDirectory() as directory:
    a, b = Path(directory) / "a.json", Path(directory) / "b.json"
    write_json(a, {
        "configuration": "demo-a", "roster_sha256": digest,
        "records": [{"id": "marker", "answer": None, "citations": []}],
    })
    write_json(b, {
        "configuration": "demo-b", "roster_sha256": digest,
        "records": read_json(Path("examples/predictions.json")),
    })
    raise SystemExit(main(["compare-models", "examples/inventory.json",
                           "examples/evaluation.json", str(a), str(b)]))
PY
```

## Measure local calls

In a fresh Python process, pass a trusted synchronous function with no arguments
to `measure`. This example exercises the timer without a model. Run it from the
checkout.

```sh
python3 -B - <<'PY'
from englib.comparison import measure, profile

record = measure(lambda: sum(range(100)), configuration="timer-demo", warm_calls=20)
print(profile(record, budgets={"cold_ms": 10, "warm_p95_ms": 1}))
PY
```

For deployment measurements replace the function with your local inference
adapter. Use fixed inputs. Complete generation, consume any stream and
synchronize the device before returning. The profiler discards returned
values. A raised exception aborts the sample. It cannot detect all deferred
work or prevent side effects inside your own adapter.

One `perf_counter_ns` interval times the first call (`cold_ms`), followed by
one interval per warm call (`warm_ms`, five by default). Load inside the
first call to include initialization. The first call does not imply empty
system caches. Repeat in fresh processes to examine cold-start variation.

To use the CLI, save the returned record with
`englib.output.write_json(Path("measurements.json"), record)` in a private
directory. The record contains `configuration`, `cold_ms`, a nonempty
`warm_ms` array and `peak_rss_bytes`. For an optional budget file use any
nonempty subset of the limits below. These figures are illustrative.

```json
{"cold_ms": 2500, "warm_p95_ms": 500, "peak_rss_bytes": 4294967296}
```

```sh
englib profile measurements.json --budgets limits.json
```

`peak_rss_bytes` is the current process's lifetime peak resident memory at
the end of the calls. Linux reports KiB, converted to bytes. macOS reports
bytes. Earlier work and other threads may dominate this peak. Child processes
and dedicated accelerator memory need separate measurement. Unavailable
memory appears as null, as does its budget check.

Each `checks` entry compares against an inclusive upper limit. With no budgets
the checks are empty. A missed limit appears as `within: false` in a successful
report. Small samples give coarse percentiles. Neither this profile nor a
matched evaluation qualifies a deployment for engineering use.
