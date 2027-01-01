# Check readings against a source

These three offline commands use Python 3.11 or newer and its standard library.
They read explicit JSON inputs and print JSON. Use only readings you have
permission to inspect. Keep the output private, including the sample IDs.
No command opens an original document or certifies a reading.

## Lay out one table

Run these invented examples from the checkout, in the same shell.

```sh
demo=$(mktemp -d)
cat > "$demo/boxes.json" <<'JSON'
{"words":[
  {"text":"Ink","left":2,"top":3,"width":12,"height":6,"confidence":95},
  {"text":"-0.50","left":34,"top":4,"width":18,"height":6,"confidence":63},
  {"text":"?","left":27,"top":19,"width":5,"height":6,"confidence":42}
]}
JSON
python3 -m englib table "$demo/boxes.json" --columns 0 30 60 > "$demo/grid.json"
cat "$demo/grid.json"
```

`table` accepts the complete output of [ocr](ocr.md) or the shorter `words`
format above. Use one tightly cropped table. Pixel coordinates start at the
top left. Each box needs integer offsets of at least zero, positive integer
dimensions, printable text and confidence from 0 through 100.

The example places `Ink` and `-0.50` in row 1. The question mark crosses
the rule at x = 30 and stays in `unplaced`. Give increasing column edges,
including the two outside edges. A box must fit completely within one column.
A box ending at x = 30 belongs to the left column and one starting at 30
belongs to the right column.

Rows and, when `--columns` is omitted, columns are estimated from overlapping
boxes. Each group shares a pixel along that axis. A word that spans the
centres of two groups stays unplaced. This heuristic can split multiword
headings and misread skewed, multiline or merged cells. Inspect the layout
and give explicit edges where possible. Blank positions have no cell.

The result keeps the original `reading`. Cell `words` and each unplaced
`word` index its original words starting at 1. Rows and columns also start
at 1. A null coordinate means the placement is uncertain. Cell text joins
words with spaces from left to right. Check the original boxes for exact
word boundaries. Flags include confidence below 80, overlapping boxes within
a cell and warnings supplied by OCR. No number is parsed or corrected.

## Compare independent readings

```sh
cat > "$demo/manual.json" <<'JSON'
{"cells":[{"row":1,"column":1,"text":"Ink"},{"row":1,"column":2,"text":"0.50"}]}
JSON
python3 -m englib compare-readings "$demo/grid.json" "$demo/manual.json"

echo '{"text":"Blue -2.50 lap"}' > "$demo/first.json"
echo '{"text":"Blue 2.50 cap"}' > "$demo/second.json"
python3 -m englib compare-readings "$demo/first.json" "$demo/second.json"
```

Compare two tables or two text readings. Tables can come from `table` or
contain hand-entered `cells` as above, one nonblank string per occupied
position. For text, supply `{"text":"..."}` or complete OCR output. When
both inputs carry OCR citations they must match. Check source identity and
independence yourself. Two readers can make the same mistake.
See [what a value applies to](table_review.md) for a shared column swap,
an original-source check and a later withdrawal.

- `differences` gives both locations and literal strings. A missing side
  appears as null. A `numeric` difference involves a digit or another
  Unicode numeric character on either side, including in mixed labels.
  All other changes are `token` differences.
- Tables compare entire cells at each row and column. `possible_moves`
  also locates identical strings found exactly once on each side at
  different positions. Repeated values remain in the positional comparison.
- Text alignment compares runs of nonspace characters, whitespace and
  line breaks. Locations are 1-based lines and character columns. Repeated
  passages can admit several alignments.
- Inspect `review` even when the readings agree. The table example reports
  the lost minus sign, the doubtful reading and an unplaced word to check
  against the original.

## Estimate the error rate

Define one unit, such as a page with any transcription error. Freeze the
complete list of eligible units, the sample size and a randomly chosen seed
before inspecting any outcomes. Each item needs a unique printable ID.
Use the same inputs when adding observations.

```sh
echo '["a","b","c","d","e"]' > "$demo/units.json"
python3 -m englib quality "$demo/units.json" --size 3 --seed demo
cat > "$demo/checks.json" <<'JSON'
[{"id":"d","outcome":"error"},{"id":"e","outcome":"ok"},{"id":"b","outcome":"unresolved"}]
JSON
python3 -m englib quality "$demo/units.json" --size 3 --seed demo --observations "$demo/checks.json"
```

The draw is `d`, `e`, `b`. Here the population could contain 1 to 4 errors.
Review sampled items against the original. Record `ok`, `error` or
`unresolved` once per sampled ID. Missing observations count separately
as `unobserved`. Duplicate and out-of-sample IDs are rejected.

Selection ranks IDs by SHA-256 of the compact ASCII-escaped JSON array
`[seed,id]` and takes the first requested number. Reordering the input has
no effect. The two-sided 95% interval assumes a simple random draw without
replacement and accurate classifications. The calculation inverts the
exact hypergeometric tails at 2.5% each. The lower endpoint treats all
unknowns as correct and the upper treats them as errors. The result gives
both counts and fractions for the entire finite population. For example,
zero errors in a sample of 10 out of 100 still allows up to 29 errors.
The interval does not cover a biased population list, selective resampling
or stopping after a favourable result.

## Python API

```python
from englib.quality import compare_readings, quality, table

grid = table({"words": [
    {"text": "Ink", "left": 2, "top": 3, "width": 12, "height": 6, "confidence": 95}
]}, columns=[0, 30])
print(compare_readings(grid, {"cells": [{"row": 1, "column": 1, "text": "Ink"}]}))
print(quality(["a", "b"], size=1, seed="demo", observations=[]))
```
