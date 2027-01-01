# Read one page offline

Use `englib ocr` to locate words on a scanned page and decide what needs
checking. Compare **every value** with the original before using it. OCR can
miss a minus sign, mistake a decimal point for noise or put a heading over
the wrong column. A high confidence score cannot establish correctness.

## Requirements

Install Tesseract 5 with English language data (`eng`) locally. PDF input
also requires Poppler's `pdftoppm`. Both commands must be on your trusted
`PATH`. You can check them with `tesseract --list-langs` and `pdftoppm -v`.
The command downloads nothing and needs no optional Python packages.

For an invented two-page example from the checkout, run the following test.
It exercises the live command when these dependencies are present and
cleans up its files automatically.

```sh
python3 -B -m unittest tests.test_ocr -v
```

## Select a page

In a private folder outside the checkout, put a permitted PDF named
`manual.pdf` beside this [inventory](inventory.md) saved as `inventory.json`.

```json
{
  "version": 1,
  "sources": [
    {
      "id": "manual-b",
      "revision": "B",
      "family": "manual",
      "path": "manual.pdf",
      "uses": ["search"]
    }
  ]
}
```

Use a new filename for the pinned inventory. Run these commands from that
folder with `englib` installed.

```sh
englib pin inventory.json > pinned.json
englib ocr pinned.json manual-b --page 1
```

Supply exactly one physical page number, counting the first sheet as 1.
Printed page labels may differ. For a single PNG or JPEG, set the source
path to the image before pinning and always select page 1. Only the chosen
source is opened by OCR. It requires search permission and a matching pin.

The Python API returns the same dictionary as the command's JSON output.

```python
from pathlib import Path
from englib.ocr import recognize

page = recognize(Path("pinned.json"), "manual-b", 1)
for word in page["words"]:
    if word["flags"]:
        print(word["text"], word["left"], word["top"], word["flags"])
```

## Read the result

- `citation` identifies the selected source, revision, SHA-256 fingerprint and
  physical page, for example `page:1`. OCR is a separate reading of the page.
  The `verify` command checks passages from ordinary readers and cannot
  validate an OCR result.
- `width` and `height` describe the processed image in pixels. PDF pages are
  rendered in grayscale with a 2,500-pixel longest edge. Raster inputs keep
  their pixel dimensions. Word boxes use `left`, `top`, `width` and `height`
  in this image, starting at zero in the upper left.
- `words` follows Tesseract's reading order. Each entry includes the recognized
  `text`, a box, one-based `order` and `line`, `confidence` from 0 to 100,
  and `flags`. Page `text` joins words with spaces and lines with newlines.
  Spacing and reading order can differ from the original. Tables, diagrams,
  equations, exponents, fractions and special symbols need visual inspection.
- `low_confidence` marks a score below 80. `number_or_symbol` marks any
  character outside A–Z and a–z, including punctuation and non-English letters.
  These review hints leave the text unchanged. Missing words have no boxes.
- Page `flags` collects all word flags. `no_words` means no visible text was
  recognized. `renderer_warning` and `ocr_warning` indicate that the respective
  tool produced diagnostics. Inspect the original even when this list is empty.

## Limits and privacy

Use trusted local files. OCR accepts one source up to 64 MiB, page numbers
from 1 through 999999 and images up to 16 million pixels with neither edge
over 12,000 pixels. Each command has 30 seconds. The parser accepts at most
8 MiB of TSV data and 50,000 words. These limits provide no sandbox for
hostile files. Input bytes travel through pipes to the tools. Keep the JSON,
which contains document content and identifiers, in private storage.
