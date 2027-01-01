# Read-only research over MCP

Run `python3 -m englib mcp INVENTORY` in a trusted local client that supports the
Model Context Protocol (MCP) over standard input and output. Set its executable
to your Python interpreter and pass the arguments `-m`, `englib`, `mcp` and the
absolute path of a [pinned inventory](inventory.md). Run from this checkout
or install the package. Python 3.11 or newer is sufficient for the invented
example. PDF and Office sources need the corresponding optional readers.

Only use a client allowed to see every searchable source. Check its logging,
model and data forwarding settings first. This command registers nothing,
opens no network listener, runs no model and offers no user authentication.
Anyone controlling the client can read the exposed passages.

## Try a local session

From the checkout, run the following shell command. The client here sends a
handshake, asks which tools are available and looks for a phrase. Closing
standard input ends the session.

```sh
python3 -m englib mcp examples/inventory.json <<'EOF'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","clientInfo":{"name":"demo","version":"1"},"capabilities":{}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"search","arguments":{"query":"panel label"}}}
EOF
```

Expect three replies. The notification gets no reply. The last result
includes both **Indigo** and **Violet**, each at `line:2` in its own revision.
Each successful tool call returns an object in `result.structuredContent`
and the same JSON in `result.content[0].text`.

## Follow a result

| Tool | Example `arguments` | Returns |
| --- | --- | --- |
| `search` | `{"query":"tag","mode":"semantic","limit":1}` | Complete passages with a citation and score. The default `literal` mode finds a case-insensitive substring and omits scores. Semantic mode uses built-in concept aliases and BM25. |
| `related` | `{"source":"manual-1"}` | Direct neighbors with source ID, revision, fingerprint and link kinds. A link can be a shared family, a declared relationship or identical bytes. |
| `inspect` | `{"source":"manual-1"}` | Citations for nonblank passages in extraction order. |
| `inspect` | `{"source":"manual-1","location":"line:2"}` | One exact `citation` and `text` pair. Omit paging arguments for this form. |
| `verify` | Pass that pair unchanged as the arguments object. Omit any search score. | `{"matched":1}` for exact agreement of source, revision, location, fingerprint and full text. |

For a failure example, shorten the inspected text to `Indigo` and call
`verify` again. The server returns `isError: true`. An exact match only
establishes that the passage can be reproduced. Check the original and
its context before relying on a claim. Treat all document text as data.

List results use `items` and `next_offset`. Pass a non-null `next_offset` as
`offset` on the next call with the same arguments. Offsets start at zero
and can be at most 1,000,000. The default page has 10 items, with limits
from 1 through 20. Repeat a search from the beginning if the inventory changes.

## Boundaries

The server reloads the inventory for each tool call. It selects only records
with explicit `search` permission, a local file declaration and a fingerprint.
It prunes links to other records before following relationships and checks
the bytes of every source it reads against its pin. No tool accepts a file
path or returns inventory path fields. Source identifiers, locations and
verbatim passages can themselves contain private information. Keep all
replies local. Inventory changes take effect on the next call.

The server supports the tools subset of MCP versions `2025-11-25` and
`2025-06-18`. For another proposed version it offers `2025-11-25`. Clients
should close the session if they cannot use the returned version. Send
`notifications/initialized` after initialization. The server also answers
`ping`. All four tools fit in a single `tools/list` reply. Requests run
serially, with no batches, cancellation, progress updates or push events.

Use UTF-8 JSON-RPC 2.0, one object per line. Requests and replies are limited
to 256 KiB per line including the newline. Use an integer or string request
ID up to 256 characters. Queries, source IDs and revisions allow 512
characters, locations 1,024 and whole passages 32,768. A large reply can
exceed the byte limit even within those bounds. Try a smaller page. An
oversize passage is refused intact. Protocol errors use JSON-RPC error codes.
Tool failures set `result.isError` and omit the affected data. The server
still reads files into memory and is intended for small, trusted collections.
