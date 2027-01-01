# Audit training material against independent questions

A family split prevents declared relatives from crossing a partition.
It cannot discover a test answer pasted into a training question. Before
fitting a model, compare the intended training, development and evaluation
questions together on the machine that holds the keys.

```sh
python3 -m englib audit examples/inventory.json examples/training.json examples/evaluation.json
```

Supply the [single-citation question files](datasets.md), not model
predictions. Use `--development FILE` for a third set. Supply the same
`--seed` used for the split. A missing citation, inconsistent source grouping,
wrong partition or unverified answer stops the audit.

The auditor compares evaluation against development and training, then
development against training. For each pair it looks for reused question IDs,
the same question or answer after normalization, shared consecutive spans of
eight words, and shorter held-out answers in the other prompts. Normalization
folds Unicode compatibility forms and case, using punctuation and spaces as
separators. For symbol-only answers such as ±, the auditor also checks for
a literal match after Unicode and whitespace normalization. This can merge distinct numbers or symbols. Even a common colour
or unit can cause a match. Review findings against the original records.

The result contains counts and up to twenty examples per pair by one-based
row number. Counts refer to matching records in the second set, once per
reason. When `requires_review` is true, inspect those records locally before
using them. A successful command means the comparison completed. It cannot
rule out paraphrases, visually similar images, unlabelled sources, or leakage
through other training data, conversations or tools. Never send the keys or
the local audit workspace to a model as training material.
