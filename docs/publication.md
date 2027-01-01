# Read selected excerpts offline

`publish` makes a standalone HTML reader with a linked contents list.
`bundle` adds a machine-readable snapshot and checksums. Neither command
uploads files or runs a server. Both require a [pinned inventory](inventory.md)
and a private selection that explicitly authorizes the requested output for
each passage. Search access alone grants no permission to publish or copy.

## Try the invented example

From the checkout, run this in a POSIX shell with Python 3.11 or newer.
The first command shows two hits. The example authorizes only one.

```sh
python3 -m englib search examples/inventory.json "panel label"
folder=$(mktemp -d) || exit 1
cat > "$folder/selection.json" <<'JSON'
[
  {
    "citation": {
      "source": "manual-1",
      "revision": "A",
      "location": "line:2",
      "sha256": "87068e128b67d501a4fb368f56ddd15ceac4789d52efc821fca015c025be0300"
    },
    "text": "The panel label is Indigo.",
    "public_label": "Demonstration panel, edition A, line 2",
    "allow": ["publish", "bundle"]
  }
]
JSON
python3 -m englib publish examples/inventory.json "$folder/selection.json" "$folder/reader"
python3 -m englib bundle examples/inventory.json "$folder/selection.json" "$folder/snapshot"
python3 -m englib check-bundle "$folder/snapshot" --query "PANEL"
```

Expect one match for Indigo. Open `$folder/reader/index.html` in a browser
and use its Find command to search. The file is self-contained. The same
reader is in `$folder/snapshot`. Keep the snapshot folder intact for checks.
Choose new output directories in an existing parent each time.

## Make a selection

1. Review a search hit against the original. Keep the hit's `citation`
   and `text` unchanged. Each hit is a **whole passage**, which can be an
   entire PDF page or a cell with multiple lines. Omit any passage you cannot
   disclose in full.
2. Add a unique `public_label` of your choice. Labels are compared after
   folding case, normalizing Unicode and collapsing spaces. Include enough approved
   information to locate the original. Then add `allow` with only the
   authorized uses, `["publish"]`, `["bundle"]` or both as above.
   Review the label and exact text together. They are the only input fields
   copied into the reader and snapshot. Text is escaped in HTML and can
   itself contain sensitive material.
3. Put the approved entries in order in a nonempty JSON array. Keep that
   file private for tracing labels back to source citations. The tools
   check the permissions you declare. They cannot establish legal rights
   or authenticate who made the declaration.

Both commands recheck current search permission, file bytes against the
inventory pin, exact source ID, revision, SHA-256, location and passage text.
Any mismatch, repeated location within a source, unexpected field or missing
grant stops the whole export. Only selected files are opened. Their original
bytes, paths, inventory fields and citation metadata are excluded from
the outputs. Do not put private metadata into labels. Optional source formats
need their usual readers during creation. Reading and checking the finished
snapshot need no original files, optional packages or network access.

## Check a snapshot

`publish` reports the SHA-256 of `index.html`. `bundle` reports the SHA-256 of
`manifest.json`, which records the byte fingerprints of `index.html` and
`passages.json`. Keep the reported manifest digest separately in a trusted
place. Supply that digest when checking a copy before opening the reader.

```sh
python3 -m englib check-bundle "$folder/snapshot" --sha256 "$trusted_digest"
```

The checker expects those three regular files and no extras. It checks
the file fingerprints, the passage format and exact reproduction of the
reader with this version of the tool. Use the same reader version when
checking. Add `--query "phrase"` to return only passages containing that
literal text, ignoring case. Without a query, the result contains only
the count and manifest digest.

Without a trusted digest, a replacement of all three files can pass.
The checks establish internal consistency and, with a trusted digest,
agreement with the saved snapshot. They cannot verify the original source,
engineering correctness or continued permission. The bundle files are
created owner-readable with write bits cleared. Anyone able to change
permissions or copy the files can edit a copy. Keep these local folders
under your control and avoid concurrent changes during use. Revoking access
in the inventory affects future builds. Existing copies remain readable.

Python callers can use `englib.publication.publish(inventory, selection, target)`,
`bundle(inventory, selection, target)` and
`check_bundle(directory, sha256=trusted_digest, query="panel")`.
Use `pathlib.Path` for all paths. The return values match the CLI's JSON.
