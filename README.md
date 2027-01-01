# Engineering Tools

Build a reference library from material you control. Follow a search result
to a specific revision and location, prepare training examples and compare
what different tools or models do with the same evidence.

Engineering Tools is designed for small, trusted local collections. The
command line and Python APIs work offline. No account, cloud service or
model is needed to try the examples.

New in v0.3.0, [compare graded runs](docs/outcomes.md) on the same
successful cases or [check two table readings](docs/table_review.md)
against a CSV or TSV original and the owner's current decision history.

## Install the release

In a Python 3.11 or newer virtual environment, install the
[release wheel](https://github.com/sgttomas/engineering-tools/releases/tag/v0.3.0)
and run the offline demo.

```sh
python3 -m pip install https://github.com/sgttomas/engineering-tools/releases/download/v0.3.0/engineering_tools-0.3.0-py3-none-any.whl
englib demo
```

Use the source archive for the guides, tests and example files below.
The release includes SHA-256 checksums for both downloads.

## Start with invented documents

From this checkout, use Python 3.11 or newer.

```sh
python3 -m englib demo
python3 -m englib --help
```

The demo creates temporary manuals and tables, checks for overlap between
training and evaluation, compares three ways to find a passage, and prepares
a training plan. It also turns five simulated SWBPIPE interactions into ten
examples of choosing the next action. It removes the temporary files on exit.
No model is fitted and no application is changed.

Try a single question about two revisions.

```sh
python3 -m englib search examples/inventory.json "panel label"
python3 -m englib split examples/inventory.json
python3 -m englib examples examples/inventory.json examples/training.json
python3 -m englib score examples/inventory.json examples/evaluation.json examples/predictions.json
```

The search finds **Indigo** in revision A and **Violet** in revision B. Both
manuals belong to one family and go to training together. The independent
test sheet is reserved for evaluation. The note has no permissions and is
excluded. Try the evaluation file in place of the training file in the
third command. The export stops before it opens the test sheet.

## Find a tool

Use `python3 -m englib COMMAND --help` for command arguments. The guides
include examples, data formats, dependencies and limits.

### Documents and reference libraries

| Work | Commands | What you can check |
| --- | --- | --- |
| [Inventory and source identity](docs/inventory.md) | `inspect`, `pin` | Validate the [inventory schema](englib/inventory.schema.json) and bind revisions to local file bytes. |
| [Classify documents](docs/cataloguing.md) | `classify` | Apply your rules to searchable text and see which terms matched. |
| [Manage revisions](docs/cataloguing.md) | `revisions` | Find exact copies and follow declared edition changes. |
| [Read scans](docs/ocr.md) | `ocr` | Locate words and flag numbers, symbols and uncertain readings. |
| [Reconstruct tables](docs/quality.md) | `table` | Map word boxes to cells and inspect unplaced words. |
| [Verify transcriptions](docs/quality.md) | `compare-readings` | Locate changes to tokens, numbers and cell positions. |
| [Check a table reading](docs/table_review.md) | `table-review` | Compare both readings with an original CSV or TSV and distinguish past decisions from a current approval. |
| [Assess quality](docs/quality.md) | `quality` | Draw a repeatable sample and bound the error count while retaining unknown outcomes. |
| [Audit coverage](docs/cataloguing.md) | `coverage` | Distinguish missing, changed, unreadable and checked material within the searchable scope. |
| [Create a reader](docs/publication.md) | `publish` | Build local, navigable HTML from individually authorized passages. |

### Search and research

| Work | Commands | What you can check |
| --- | --- | --- |
| [Find concepts](docs/retrieval.md) | `search`, `semantic` | Compare literal phrases with ranked text and configurable synonym groups. |
| [Explore relationships](docs/retrieval.md) | `related` | Walk visible editions, links and nearby passages. |
| [Connect a local agent](docs/research_mcp.md) | `mcp` | Expose four read-only research tools over standard input and output. |
| [Check evidence](docs/evidence.md) | `verify`, `claims` | Replay citations and bind a person's judgment to the exact claim and evidence. |
| [Make a portable library](docs/publication.md) | `bundle`, `check-bundle` | Select approved excerpts and check the resulting snapshot offline. |
| [Benchmark retrieval](docs/retrieval.md) | `benchmark` | Measure hits and ranks against independent source locations. |

### Training and model development

| Work | Commands | What you can check |
| --- | --- | --- |
| [Build datasets](docs/datasets.md) | `split`, `examples`, `score` | Keep related sources together and check exact answers and citations. |
| [Generate controls](docs/generation.md) | `synthetic` | Make invented documents with separate candidate questions and private keys. |
| [Generate questions](docs/generation.md) | `questions` | Produce training questions grounded in permitted lines and cells. |
| [Coordinate teachers](docs/teachers.md) | `teachers` | Prepare requests and check responses or run trusted Python adapters. |
| [Build preferences](docs/teachers.md) | `preferences` | Pair verified answers with grounded mistakes and track failed attempts separately. |
| [Audit contamination](docs/audit.md) | `audit` | Check permissions and flag matching prompts, answers and spans across partitions. |
| [Build vision datasets](docs/generation.md) | `vision-examples` | Match reviewed transcripts to the exact page images. |
| [Fine-tune locally](docs/tuning.md) | `fine-tune`, `tune-operator` | Plan or explicitly fit a CPU update to a supported model's final normalization layer. |
| [Compare model runs](docs/comparison.md) | `roster-hash`, `compare-models` | Compare outcomes on a fixed roster, including omissions and errors. |
| [Compare graded results](docs/outcomes.md) | `compare-outcomes` | Find the cases every configuration passed and compare output tokens where all supplied measurements. |
| [Profile a deployment](docs/comparison.md) | `profile` | Measure a callable in Python and check saved latency and memory measurements against budgets. |

### Engineering application operators

| Work | Commands | What you can check |
| --- | --- | --- |
| [Build an application corpus](docs/corpus.md) | `corpus` | Trace each target action to a manual, declaration and verified interaction. |
| [Connect a solver](docs/operator.md) | `operator-run` | Rehearse steps with the spring example or implement an application adapter in Python. |
| [Verify calculations](docs/calculation.md) | `check-calculation` | Recompute quantities from explicit arithmetic, units, tolerances and constraints. |
| [Evaluate an operator](docs/operator.md) | `operator-eval` | Score full interactions, including appropriate clarification and refusal. |
| [Practice SWBPIPE operations](docs/swbpipe.md) | `swbpipe-kit` | Prepare lessons, rehearse two proposed edits and check a supplied validation receipt. |

## Install and use with your own material

For a shorter command, install in a virtual environment with
`python3 -m pip install .` and use `englib`. UTF-8 text, Markdown, CSV and
TSV work with Python alone. Optional extras are `pdf` for PDF text layers,
`office` for DOCX and XLSX, `vision` for image checks and `tuning` for
local model fitting. For example, `python3 -m pip install '.[pdf,office]'`.
OCR uses local Tesseract with English data and Poppler for PDFs.

1. Keep your documents and [inventory](docs/inventory.md) outside the checkout.
   Assign permissions for each purpose. Do not assume a searchable document
   may be used for training or redistribution.
2. Review results against the original. Record uncertainty. An exact match
   cannot establish engineering suitability or professional approval.
3. Treat outputs as private, including local paths, IDs, checksums, images and
   model updates. The commands trust you to control local files, adapters,
   inputs and callers. This is not a sandbox. A local MCP client could pass
   what it reads to another service.
4. Read each guide before using its output. A command can finish successfully
   and report a failed comparison. Check the result. A simulation cannot
   qualify a model or establish that a live engineering application works.

## Development

Run `python3 -B -m unittest discover -v`. Optional tests skip when the
corresponding dependencies are absent. For full coverage install the four
extras, `jsonschema`, Tesseract and Poppler. The fitting test uses a tiny
random model built in memory and local temporary files.

See [adding a tool](docs/extensions.md). Use invented fixtures only and
review all staged changes. Never include a user's collection or generated
work products in a software release.

## Licence

Engineering Tools is available under the [MIT License](LICENSE).
The licence covers this software and its accompanying documentation.
Third-party dependencies, models and any documents you supply retain their
own terms.
