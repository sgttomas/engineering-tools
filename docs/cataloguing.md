# Catalogue a local collection

All three commands use [inventory version 1](inventory.md). They consider
only sources with `search` permission and leave files unchanged. Keep the
results private. The examples run from the checkout on macOS or Linux.
Substitute paths to JSON files for `/dev/stdin` to reuse your inputs.
The text examples need only Python 3.11 or newer. PDF and Office text
extraction uses the same optional readers and limits as search.

## Classify passages

```sh
python3 -m englib classify examples/inventory.json /dev/stdin <<'JSON'
{
  "document_type": {"guide": ["manual"]},
  "discipline": {"mechanical": ["pump"]},
  "topic": {"colour": ["Violet"]}
}
JSON
```

Supply one or more of the three dimensions shown. Each label takes a
nonempty list of literal terms. A match needs any one term within a
single passage, ignoring case. Every matching term, label and passage
citation appears once per rule and location. Multiple labels may match.
Unmatched and omitted dimensions appear in `unknown`. Here only revision
B matches the topic. A missing pin, changed file or extraction failure
stops classification. Use `coverage` to check availability first.

## Compare editions

```sh
python3 -m englib revisions examples/inventory.json
python3 -m englib revisions examples/inventory.json --supersedes /dev/stdin <<'JSON'
{"manual-2": ["manual-1"]}
JSON
```

Group editions by inventory family. The optional mapping gives each
successor ID and the edition IDs it directly supersedes. Links must stay
within one family and cannot form cycles. The second command lists
`manual-2` in the `superseded_by` field of `manual-1`. An empty list means
no successor was declared. Dates, revision labels, inventory order and
`related` links establish no precedence.

`exact_duplicates` groups IDs with the same checked SHA-256, even across
families. Editions without a path or fingerprint have `bytes_checked` set
to false and never enter a duplicate group. Failure to read a pinned
file or match its fingerprint stops the comparison.

## Measure coverage

```sh
python3 -m englib coverage examples/inventory.json
python3 -m englib search examples/inventory.json "panel label" |
  python3 -m englib coverage examples/inventory.json --hits /dev/stdin
python3 -m englib coverage examples/inventory.json --locations /dev/stdin <<'JSON'
{"manual-1": ["line:2", "line:3"], "manual-2": ["line:2"]}
JSON
```

The source counts distinguish excluded, missing or inaccessible, unpinned,
stale, unreadable and readable files. A declared path without a pin
counts as unpinned without opening it. Reader failures, including absent
optional readers, count as unreadable.

By default the location counts cover every extracted passage. The second
command verifies two of four readable lines. Supply `--locations` to count
only expected locations, using exact reader names. The last example counts
three locations, including one missing line. This can reveal gaps in a
partial extraction. Source counts always cover the full inventory.

`--hits` accepts saved search results. Each location may appear once.
When using both options, all hits must be in the declared set. Hits or
declarations referring to unknown or excluded IDs are rejected.
`verified` counts readable locations with an exact match on source ID,
revision, fingerprint, location and whole passage text. The remaining
readable locations are `unverified`. Unreproduced hits count separately
as `unmatched_hits`. Verification establishes repeatability only. Inspect
the original before relying on any value.

## Python API

Import `classify(root, sources, rules)`, `revisions(root, sources,
supersedes=...)` and `coverage(root, sources, locations=..., hits=...)`
from `englib.cataloguing`. Use the inventory's parent directory as a
`Path` for `root`, `englib.library.load(inventory)` for `sources`, and
decoded JSON objects for the other arguments. Omit optional inputs to
use the same defaults as the commands.
