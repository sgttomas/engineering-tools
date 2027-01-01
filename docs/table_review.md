# What does this value apply to?

Can we quote **20 mm** as the Low mark for item A in a bench trial?
Two readers independently reported Low 20 and High 10. All the numbers
they found are on the sheet.

Here is the complete invented original, mark sheet M, revision A, sheet 1.
Reference Library supplied the example of two readers swapping Low and High.

| Item | Low (mm)* | High (mm) |
| --- | ---: | ---: |
| A | 10 | 20 |

\* Low applies to bench trials only.

## Decide from the original

1. Name the item, condition and proposed use. Locate the document,
   revision, physical page or sheet, table and region. On paper, inspect
   the rendered original, including material outside a crop.
2. Trace the cell to its row and through every governing heading. Keep
   signs, precision, units, ranges, exceptions and the extent of each note.
   Leave a blank blank. If the heading spans two columns ambiguously, a
   character is unreadable or the note is missing, record the issue and
   withhold the affected claim.
3. Compare each reading with that original. Here the readers agree with
   each other. Each has two misplaced values. Cell C2 really says 20,
   but C1 says High. **Withhold 20 mm for Low.** B2 says 10 under B1
   and the note limits it to bench trials. Preserve the two readings
   and have the correction independently checked before use.
4. Try an original that actually prints Low 20 and High 10. Transcribe
   it as printed and raise any concern about its meaning separately.
   Never sort the numbers to decide which transcription is right.

## Check the intended use

Now suppose a reviewer has approved quoting the corrected **10 mm** Low
mark for field installation. The exact record and approval can match.
The note still says **bench trials only**. Withhold the field quotation
and ask for a source that covers installation. This holds whether the
reviewer included the note in the selected context or overlooked it.

Reference Library identified this failure in an independent exercise.
The check reports `applicability_assessed_by_tool: false` even when
`matches_current_approval` is true and `holds` is empty. The reader
must decide whether the printed conditions support the proposed use.

## Decide whether the old check still applies

Recover the exact original, both readings, proposed value and governing
context that the reviewer saw. Establish the latest applicable decision
from the responsible source owner. Check permissions, revision, intended
use and open issues again. A verified quotation, an old approval or a
successful export alone cannot answer this question.

| What changed? | What can we conclude? |
| --- | --- |
| The approved comparison is intact, but current history is unavailable | Reproduce the old finding only. Withhold current reliance. |
| A heading, unit, note, reading or revision changed | Keep the earlier evidence. Examine the new basis independently. |
| A later decision reopened or withdrew approval | The older approval remains visible. Withhold the value for that use. |
| A copy of the approval arrived after withdrawal | Preserve its original identity and order. The withdrawal still governs. |
| A decision applies only to another item or purpose | Keep the histories separate. Check that the scope is genuinely different. |

## Try it offline

Use Engineering Tools v0.3.0 or newer with Python 3.11 or newer.
The CSV here **is** the original. The note occupies
A3. For a scan, spreadsheet or PDF, a CSV extract cannot establish what
was printed, which cells were merged or which pages were omitted.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from englib.inventory import parse_inventory, pin
from englib.library import citation
from englib.table_review import table_review

def reading(reader, low, high):
    rows = [["Item", "Low (mm)*", "High (mm)"], ["A", low, high],
            ["* Low applies to bench trials only."]]
    cells = [{"row": r, "column": c, "text": text}
             for r, row in enumerate(rows, 1) for c, text in enumerate(row, 1)]
    return {"id": reader + "-1", "reader": reader, "cells": cells}

with TemporaryDirectory() as folder:
    root = Path(folder)
    (root / "m.csv").write_text(
        "Item,Low (mm)*,High (mm)\nA,10,20\n* Low applies to bench trials only.\n",
        encoding="utf-8")
    sources = pin(root, parse_inventory({"version": 1, "sources": [
        {"id": "m-a", "revision": "A", "family": "m", "uses": ["search"], "path": "m.csv"}
    ]}))
    case = {
        "subject": "item-A-low", "purpose": "bench trial quotation",
        "citation": citation(sources[0], "cell:B2"), "value": "20",
        "context": {"cell:A2": "A", "cell:B1": "Low (mm)*",
                    "cell:A3": "* Low applies to bench trials only."},
        "first": reading("one", "20", "10"), "second": reading("two", "20", "10"),
        "unresolved": [],
    }
    print(table_review(root, sources, case, [])["differences"])
    corrected = case | {"value": "10", "first": reading("three", "10", "20"),
                        "second": reading("four", "10", "20")}
    check = table_review(root, sources, corrected, [])
    approval = {
        "subject": case["subject"], "purpose": case["purpose"], "sequence": 1,
        "id": "d1", "basis_sha256": check["basis_sha256"], "reviewer": "five",
        "decision": "approved", "reason": "Checked the original, heading and trial note",
    }
    withdrawal = approval | {"id": "d2", "sequence": 2, "decision": "withdrawn",
                             "reason": "The owner withdrew this sheet for trial use"}
    # Simulate the owner's independently maintained history in this invented example.
    for history in ([approval], [approval, withdrawal]):
        owner = table_review(root, sources, corrected, history)["history_sha256"]
        result = table_review(root, sources, corrected, history + [approval],
                              current_history_sha256=owner)
        print(result["matches_current_approval"], result["holds"])
    stale = table_review(root, sources, corrected, [approval], current_history_sha256=owner)
    print(stale["decisions"], stale["holds"])

    # A genuine approval can still be mistaken about the proposed use.
    field = corrected | {"purpose": "field installation"}
    mistaken = approval | {
        "id": "d3", "purpose": field["purpose"], "reason": "Accepted for installation",
        "basis_sha256": table_review(root, sources, field, [])["basis_sha256"],
    }
    owner = table_review(root, sources, field, [mistaken])["history_sha256"]
    field_check = table_review(root, sources, field, [mistaken], current_history_sha256=owner)
    print(field_check["matches_current_approval"], field_check["applicability_assessed_by_tool"])
PY
```

Expect zero differences between readers and two against the original
for each reader. The corrected comparison matches the first approval.
The withdrawal holds it even after copying the approval. Replaying the old
file against the new digest shows the old decision and `history_not_confirmed`.
The final line prints `True False`. The field approval matches, but the
printed restriction still rules out that use.

## Use your own records

```sh
python3 -m englib table-review inventory.json case.json history.json
python3 -m englib table-review inventory.json case.json history.json --current-history-sha256 "$OWNER_DIGEST"
```

- Use a [pinned inventory](inventory.md) with search permission. Supply a
  single complete CSV or TSV original. Keep the case, history and resulting
  report private and separate from inventoried files.
- Use the case fields above. Keep `subject` and `purpose` stable across
  revisions of the same decision. Supply the exact target text and location,
  plus context cells for the row, column, units and all relevant qualifiers.
  Include every nonblank position in both [hand-entered readings](quality.md#compare-independent-readings).
  Give each reading an ID and reader. List unresolved issues explicitly.
  Retain originals when correcting a reading.
- Choose distinct reader and reviewer labels. The check applies Unicode
  NFKC normalization, then case folding, to these labels. For example,
  `R2`, `r2` and `R²` identify the same reader. Expect `same_reader` if
  the two readers coincide or `reviewer_is_reader` if the latest approver
  matches a reader. This comparison leaves printed cell text unchanged.
- Start with an empty history array to obtain `basis_sha256`. It covers
  the complete case, including the pinned citation, ordered readings and
  context. A reviewer who examined that basis records a decision separately.
  The tool never creates an approval.
- Each decision requires the fields in the example. Use a globally unique
  decision ID and a positive sequence number assigned by the owner within
  that subject and purpose. Valid decisions are `approved`, `unresolved`
  and `withdrawn`. An exact copy counts once. Conflicting copies and tied
  sequences for that use are rejected. The latest applicable decision
  governs, even if it concerns a different revision of the same subject.
- Obtain `OWNER_DIGEST` independently from the owner of the current complete
  history for that use. It is the `history_sha256` of the scoped decisions,
  deduplicated and ordered by sequence. Computing it from the file being
  challenged would let a stale copy confirm itself. Both digests use SHA-256
  of Python's ASCII JSON with sorted keys and compact separators.

Check `decisions` for historical matches and `holds` for any outstanding
conditions. A zero exit status means the check ran. A missing or changed
source can stop it entirely. Replay the permitted historical inputs
separately if available. Never treat an absent result as a pass.

`matches_current_approval` requires exact readings, matching text and context,
no declared uncertainty, distinct reader and reviewer labels, a confirmed
history and a latest approval on this basis. It cannot authenticate people,
the supplied history or the selected scope. A same-row and same-column
cell can still be the wrong headings. The practitioner must establish
meaning, completeness, permission for the intended use and fitness for
reliance. This check never authorizes training, export or engineering use.
