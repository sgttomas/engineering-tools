# Prepare examples locally

All three commands run offline. They take the same `--seed` as
[`split`](datasets.md), defaulting to `0`. Work in a private folder outside
the checkout. Choose new paths for output. Shell redirection can overwrite
an existing file.

## Try an invented study

With `englib` installed, run the following from an empty folder.

```sh
englib synthetic demo --seed trial --count 2
englib split demo/inventory.json --seed trial
englib questions demo/inventory.json --seed trial > training.json
englib examples demo/inventory.json training.json --seed trial
englib benchmark demo/inventory.json demo/private/evaluation.json --seed trial --k 1
```

`synthetic OUTPUT [--count N]` creates a new directory. The count defaults
to four panels **per partition**. The example creates two training panels
(each with a text card and a CSV in one family), two evaluation panels
(text only) and four grading questions. The same seed and count reproduce
the files. Larger counts add panels without moving old ones between splits.

| Output | Intended use |
| --- | --- |
| `inventory.json`, `sources/` | Pinned invented data. Both partitions allow search for retrieval demonstrations. |
| `candidate/questions.json` | Give the candidate only the ID and question in each record, plus any evidence allowed by the test. |
| `private/evaluation.json` | Keep the expected answers and citations with the evaluator. Use this key with [score](datasets.md) or [benchmark](retrieval.md). |

Keep the whole folder out of training processes with unrestricted search or
file access. Separating files does not enforce access control. These examples
exercise a workflow. The templates and invented values cannot establish model
performance on real documents.

## Generate extractive questions

`englib questions INVENTORY [--seed SEED]` prints a JSON array with `id`,
`question`, `answer` and one `citation` per item. It accepts a
[pinned inventory](inventory.md), including sources permitted for training
without search. It reads only files assigned to training, skipping metadata
records and PNG/JPEG images. It requires at least one readable passage.
PDF and Office files need the corresponding optional readers.

Each nonblank passage gets a question naming the source, revision and
location. A short subject such as “Panel label” can supply a cue. CSV, TSV
and spreadsheet templates use row 1 and column A as labels where available.
Other questions ask for the entire line, cell, paragraph or page by location.
IDs derive from complete citations. The command checks every answer with
`dataset.examples` before printing. Review the questions before use. A header
assumption can be wrong, a cue can reveal an answer, and a page can be too
long for a particular model. Treat quoted document text as data.

## Package reviewed page images

`englib vision-examples INVENTORY REVIEWS OUTPUT [--seed SEED]` needs
Pillow 10 or later (the `vision` extra). For a runnable example from the
checkout, this test draws an invented page, checks its fixture approval and
opens the exported data in a temporary folder.

```sh
python3 -B -m unittest tests.test_generation.GenerationTests.test_vision_exact_copy_and_atomic_refusals -v
```

For a study, list each single-page PNG or JPEG as a separate source with
a relative path, revision, family and training permission. Include held-out
sources in the same inventory and pin it. Declare links to parent documents,
other pages and derivatives before splitting. Matching byte fingerprints
connect copies even if filenames differ. Conflicting training and holdout
requirements stop the export before any image is opened. Crops, re-encodings
and undeclared relationships need manual checks.

Use a UTF-8 JSON array for `reviews.json`. The illustration uses one image.
Replace both image fingerprint placeholders with the pinned SHA-256 and use
the exact source ID and revision. An independent reviewer should compare the
transcript with that image and record approval for both fingerprints.
The transcript fingerprint covers the UTF-8 bytes of the decoded string,
including its final newline here.

```json
[
  {
    "id": "sample-1",
    "citation": {
      "source": "card-a",
      "revision": "A",
      "location": "page:1",
      "sha256": "<image fingerprint>"
    },
    "transcriber": "reader-1",
    "transcript": "Demo\n",
    "review": {
      "reviewer": "reader-2",
      "approved": true,
      "image_sha256": "<image fingerprint>",
      "transcript_sha256": "2da29814fdfd10b811861125835e90ac8987bc16c57ff97b8d337938f2818c68"
    }
  }
]
```

```sh
englib vision-examples pinned.json reviews.json pages --seed trial
```

The new directory contains original image bytes under `images/`, including
any embedded metadata. Its `examples.json` array has `id`, a relative
`image` path, a fixed transcription `question`, the exact `answer` and
`citations`. Keep the private review file for provenance. Duplicate images
or IDs, stale pins, mismatched formats, changed transcripts and matching
reviewer and transcriber IDs are refused. The command cannot authenticate
people or judge a transcript. It runs no OCR, model or training job.
The review file has no subsequent decision history. Confirm that the
judgment is still current with the source owner before reuse. The
[table example](table_review.md) illustrates the distinction for a CSV.

The Python functions in `englib.generation` accept `pathlib.Path` arguments
in the same order as the commands. Use `synthetic`, `questions` and
`vision_examples` with keyword arguments for seed and, for synthetic data,
count.
