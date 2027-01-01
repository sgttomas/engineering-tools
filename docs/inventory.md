# Reference inventory, version 1

An inventory identifies each revision separately. It can describe sources
before any text is available. Search and evidence checks also need a local
file and a fingerprint.

## Start with one file

In a working folder outside the checkout, put a UTF-8 file named
`maintenance.txt` beside a new `inventory.json`. Give it this shape.

```json
{
  "version": 1,
  "sources": [
    {
      "id": "guide-b",
      "revision": "B",
      "family": "guide",
      "uses": ["search"],
      "path": "maintenance.txt"
    }
  ]
}
```

From that folder, using the installed command, run the following. Choose a
new output filename. Shell redirection truncates any existing file before
a program can read it. Never redirect a command into its input.

```sh
englib inspect inventory.json
englib pin inventory.json > pinned.json
englib search pinned.json "panel" > hits.json
englib verify pinned.json hits.json
```

Choose a phrase present in your file. A search with no matches returns an
empty array. Verification requires at least one hit and compares every hit
with the current extraction. A match says that the cited passage and file
version are reproducible. It cannot show that a transcription is faithful to
a printed page or that the passage supports an engineering decision.

## Fields

| Source field | Meaning |
| --- | --- |
| `id` | Unique, stable local identifier for one version. Never reuse it after editing the file. |
| `revision` | Human-readable version label. Use an explicit local label for an undated source. |
| `family` | Group all revisions and close variants that must stay in one partition. |
| `title` | Optional local display name. |
| `uses` | Optional array drawn from `search`, `training`, `development` and `evaluation`. Omission or an empty list excludes the source from file reads and assignment. |
| `related` | Optional array of other source IDs. Declare links to derivatives or sources that share material. Links are symmetric for splitting. |
| `path` | Optional file relative to the inventory directory. Use forward slashes. Absolute paths, parent segments and symbolic links are rejected. |
| `sha256` | Optional lowercase SHA-256 of the file. Required before local search, verification or inclusion of a file in dataset planning. |

IDs, revision labels and family names are case-sensitive strings. Avoid
identifying information in IDs. The [schema](../englib/inventory.schema.json)
describes record structure. The Python validator also checks cross-record
links and uniqueness. Repeated JSON keys, unknown fields and unknown uses
are errors. Use `englib.inventory.parse_inventory(mapping)` to validate a
mapping from another catalogue. Keep the map from IDs to private records
under the collection owner's control.

`inspect` validates metadata and reports counts. It never opens documents.
`pin` reads only files with declared uses, adds missing fingerprints and
refuses to replace stale ones. It preserves all metadata including excluded
rows in the local inventory. For a changed source, record a new ID, revision
and file with the same family and reconsider permissions. Do not edit the
old version in place.

## Locations and limits

| Format | Location and returned value |
| --- | --- |
| UTF-8 text and Markdown | `line:2` is the second physical line, including blank lines in the count. |
| UTF-8 CSV and TSV | `cell:B2` is the second field of the second logical record. Quoted line breaks remain within a field. |
| PDF with a text layer | `page:2` is the second physical page, irrespective of printed numbering. The reader uses pypdf. |
| XLSX | `'Run 1'!B2` is the cell value as read by openpyxl. Formulas remain expressions. Display formatting is omitted. |
| DOCX | `paragraph 2` or `table 1 row 2 column 1` identifies a body paragraph or top-level table cell, read by python-docx. |

Search matches a literal phrase within a single nonblank passage, ignoring
case but preserving spaces. PDF reading order can differ from the page.
Pages without readable text are skipped. A PDF parser warning or error
stops extraction for that file. An entirely unreadable source fails the operation. The
Word reader omits headers, footnotes, nested tables and drawings. Merged
cells appear once. The Excel reader skips hidden sheets, rows and columns.
Visibility and styling are unreliable privacy controls. Only admit a file
when the entire file is permitted for the declared operations.

Keep questions, answer keys, selection rules and other side inputs separate
from the files listed as sources. Inventory-based commands check local file
identities, including hard links, before reading these side inputs. They may
inspect file metadata for this check. A file copied elsewhere with a new
identity is outside this safeguard. Check what you supply, including every
manual question and prompt, before using it.

Use a stable local folder that you control. Reading is in memory, with no
sandbox or resource limits for hostile files. Keep the original documents
available for inspection. The toolkit does not manage credentials, enforce
file permissions or remove sensitive text.
