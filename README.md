# Engineering Library Tools

Build a local inventory, find a passage in a specific revision and check
whether an answer matches the cited evidence. The same inventory can keep
related sources together when preparing training and evaluation datasets.

This is a development preview. The core commands run offline with Python
3.11 or newer. They need no service, model, GPU or third-party package.
The examples use invented documents.

## Try it from the checkout

```sh
python3 -m englib inspect examples/inventory.json
python3 -m englib search examples/inventory.json "panel label"
python3 -m englib split examples/inventory.json
python3 -m englib examples examples/inventory.json examples/training.json
python3 -m englib score examples/inventory.json examples/evaluation.json examples/predictions.json
```

The search finds **Indigo** in revision A and **Violet** in revision B.
Each result identifies the source, revision, location and fingerprint of
the original bytes. A colleague can save these results in a local JSON file
and run `python3 -m englib verify examples/inventory.json RESULTS.json` to
check that the passages still match.

The two manuals belong to one family. Both go to training. An independent
test sheet is reserved for evaluation. The note has no permissions and is
excluded. The example prediction cites the right cell, so one answer passes.
Try passing `examples/evaluation.json` to the `examples` command in place of
`examples/training.json`. The command refuses the request before opening
the test sheet.

## Use your own material

A reference library can start with a folder and a JSON inventory. An existing
document manager can also supply the inventory. Users decide which files
belong together, who can access them and which uses they permit.

1. Keep the inventory and source files **outside this checkout**. Follow the
   [source format](docs/inventory.md) and [JSON Schema](englib/inventory.schema.json).
2. Run `inspect` to check the declarations, then `pin` to record the file
   fingerprints. Write the result to a new file in the inventory directory.
3. Search the pinned inventory. Check the original before relying on a result.
   For training or evaluation, follow the [dataset guide](docs/datasets.md).

The commands print JSON to standard output. Keep results private. Even a
source ID, file fingerprint or split assignment can disclose information about
a collection. Treat documents and inventories as trusted local inputs. The
tools have no network service, user accounts or operating-system access controls.

## Formats and installation

Text, Markdown, CSV and TSV work with the standard library. Install the package
in a virtual environment for the `englib` command. The optional readers handle
PDF text layers, Word documents and Excel workbooks.

```sh
python3 -m pip install .
# Include both optional readers if needed
python3 -m pip install '.[pdf,office]'
```

Each invocation reads permitted files on demand and keeps the results in
memory. The preview is intended for small local collections. It does not
perform OCR, evaluate engineering correctness, discover every relationship
between documents or train models.

## Check the implementation

```sh
python3 -B -m unittest discover -v
```

Tests for optional packages skip when those packages are absent. Install
`.[pdf,office]` and `jsonschema` in the test environment for the full suite.

Use only invented fixtures in contributions. Keep real collections, local
configuration, prompts, answers, logs, datasets, model outputs and credentials
out of version control. The ignore file helps prevent accidental additions.
Review the actual staged contents before committing.
