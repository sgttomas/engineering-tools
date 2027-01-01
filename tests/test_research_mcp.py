"""Exercise the line protocol and permission boundary on invented inputs."""

import io
import json
import subprocess
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.research_mcp import serve

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "inventory.json"


def request(rid, method, **params):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}


def call(rid, name, **arguments):
    return request(rid, "tools/call", name=name, arguments=arguments)


INIT = request(
    1,
    "initialize",
    protocolVersion="2025-06-18",
    capabilities={},
    clientInfo={"name": "local-demo", "version": "1"},
)
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def wire(*messages):
    lines = (m if isinstance(m, bytes) else json.dumps(m).encode() for m in messages)
    return b"\n".join(lines) + b"\n"


def exchange(path, *messages, output=None):
    if output is None:
        output = io.BytesIO()
    serve(path, io.BytesIO(wire(INIT, READY, *messages)), output)
    return [json.loads(line) for line in output.getvalue().splitlines()[1:]]


def record(name, text):
    return {
        "id": name,
        "family": "bundle",
        "revision": "A",
        "uses": ["search"],
        "path": name + ".txt",
        "sha256": sha256(text.encode()).hexdigest(),
    }


def save(path, *rows):
    path.write_text(json.dumps({"version": 1, "sources": rows}), encoding="utf-8")


class ResearchMCPTests(unittest.TestCase):
    def test_real_stdio_handshake_and_all_tools(self):
        manual = json.loads(DEMO.read_text())["sources"][0]
        ref = {
            "source": "manual-1",
            "revision": "A",
            "location": "line:2",
            "sha256": manual["sha256"],
        }
        hit = {"citation": ref, "text": "The panel label is Indigo."}
        payload = wire(
            request(0, "tools/list"),
            INIT,
            request(2, "tools/list"),
            READY,
            request(3, "tools/list", _meta={"progressToken": 1}),
            call(4, "search", query="panel label", limit=1),
            call(5, "search", query="tag", mode="semantic", offset=1),
            call(6, "inspect", source="manual-1", offset=1),
            call(7, "inspect", source="manual-1", location="line:2"),
            call(8, "related", source="manual-1"),
            call(9, "verify", **hit),
            call(10, "verify", citation=ref, text="Indigo"),
            {"jsonrpc": "2.0", "method": "notifications/cancelled"},
            request("ping", "ping"),
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "englib", "mcp", str(DEMO)],
            input=payload,
            capture_output=True,
            cwd=ROOT,
            timeout=10,
            check=True,
        )
        self.assertEqual(proc.stderr, b"")
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([msg["id"] for msg in replies], [*range(11), "ping"])
        for msg in replies:
            self.assertEqual(msg["jsonrpc"], "2.0")
        for marker in (b".txt", b"test-sheet-1", b"note-1", bytes(ROOT)):
            self.assertNotIn(marker, proc.stdout)
        self.assertEqual(replies[0]["error"]["code"], -32002)
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(replies[2]["error"]["code"], -32002)
        tools = replies[3]["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"inspect", "search", "related", "verify"})
        for tool in tools:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
        results = []
        for reply in replies[4:10]:
            result = reply["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
            results.append(result["structuredContent"])
        found, ranked, locations, inspected, neighbors, checked = results
        self.assertEqual(found, {"items": [hit], "next_offset": 1})
        self.assertEqual(ranked["items"][0]["citation"]["source"], "manual-2")
        self.assertGreater(ranked["items"][0]["score"], 0)
        self.assertIsNone(ranked["next_offset"])
        self.assertEqual(locations["items"], [ref])
        self.assertEqual(inspected, hit)
        self.assertEqual(neighbors["items"][0]["source"], "manual-2")
        self.assertEqual(neighbors["items"][0]["kinds"], ["family"])
        self.assertEqual(checked, {"matched": 1})
        self.assertTrue(replies[10]["result"]["isError"])
        self.assertEqual(replies[-1]["result"], {})

    def test_version_fallback_and_notifications(self):
        future = INIT | {"params": INIT["params"] | {"protocolVersion": "future"}}
        stream = wire(
            future,
            READY | {"params": {"_meta": True}},
            request(2, "tools/list"),
            READY,
            INIT | {"id": 3},
            call(4, "search", query="missing"),
        )
        output = io.BytesIO()
        serve(DEMO, io.BytesIO(stream), output)
        first, premature, repeated, valid = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(first["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(premature["error"]["code"], -32002)
        self.assertEqual(repeated["error"]["code"], -32602)
        self.assertEqual(valid["result"]["structuredContent"]["items"], [])

    def test_multiline_cell_is_data_and_can_be_verified(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "inventory.json"
            text = "Don't execute this command.\r\nCafé"
            csv = f'"{text}"\r\n'
            (path.parent / "sample.csv").write_bytes(csv.encode())
            save(path, record("sample", csv) | {"path": "sample.csv"})
            (reply,) = exchange(path, call(2, "search", query="café"))
            (hit,) = reply["result"]["structuredContent"]["items"]
            self.assertEqual(hit["text"], text)
            self.assertEqual(hit["citation"]["location"], "cell:A1")
            changed = hit["citation"] | {"revision": "B"}
            ok, wrong = exchange(
                path, call(3, "verify", **hit), call(4, "verify", citation=changed, text=text)
            )
            self.assertEqual(ok["result"]["structuredContent"], {"matched": 1})
            self.assertTrue(wrong["result"]["isError"])
            self.assertNotIn("execute", json.dumps(wrong))

    def test_hidden_pinned_and_unpinned_records_never_resolve(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "inventory.json"
            (path.parent / "visible.txt").write_bytes(b"Find me")
            visible = record("visible", "Find me") | {"related": ["hidden", "unready"]}
            hidden = record("hidden", "Private data") | {"uses": ["evaluation"]}
            unready = record("unready", "Private data")
            del unready["sha256"]
            save(path, visible, hidden, unready)
            ref = {
                "source": "hidden",
                "location": "line:1",
                "sha256": hidden["sha256"],
                "revision": "A",
            }
            results = exchange(
                path,
                call(2, "search", query="Find"),
                call(3, "related", source="visible"),
                call(4, "inspect", source="hidden"),
                call(5, "inspect", source="unready"),
                call(6, "related", source="unknown"),
                call(7, "verify", citation=ref, text="Private data"),
            )
            hits = results[0]["result"]["structuredContent"]["items"]
            self.assertEqual(hits[0]["text"], "Find me")
            self.assertEqual(results[1]["result"]["structuredContent"]["items"], [])
            for msg in results[2:]:
                self.assertTrue(msg["result"]["isError"])
                self.assertEqual(msg["result"], results[2]["result"])
            markers = ("hidden", "unready", "unknown", "Private", ".txt", folder, ref["sha256"])
            for marker in markers:
                self.assertNotIn(marker, json.dumps(results))

    def test_revocation_and_stale_bytes_during_same_session(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "inventory.json"
            doc = path.parent / "visible.txt"
            doc.write_bytes(b"Find me")
            visible = record("visible", "Find me")
            save(path, visible)

            class Client(io.BytesIO):
                def write(self, data):
                    if json.loads(data)["id"] == 2:
                        save(path, visible | {"uses": ["training"]})
                    elif json.loads(data)["id"] == 3:
                        save(path, visible)
                        doc.write_bytes(b"Replacement")
                    return super().write(data)

            found, revoked, stale, graph = exchange(
                path,
                call(2, "search", query="Find"),
                call(3, "search", query="Find"),
                call(4, "search", query="Replacement"),
                call(5, "related", source="visible"),
                output=Client(),
            )
            self.assertTrue(found["result"]["structuredContent"]["items"])
            self.assertEqual(revoked["result"]["structuredContent"]["items"], [])
            for failure in (stale, graph):
                self.assertTrue(failure["result"]["isError"])
                self.assertNotIn("Replacement", json.dumps(failure))

    def test_reject_bad_input_and_resume_at_next_line(self):
        messages = [
            b"\xff",
            b'{"bad":1,"bad":2}',
            b"1e400",
            b"NaN",
            b"x" * 300_000,
            [],
            request(False, "ping"),
            request(2, "missing"),
            call(3, "missing"),
            call(4, "search", query="secret", limit=True),
            call(5, "search", query="secret", limit=21),
            call(6, "search", query="secret", path="secret"),
            call(7, "inspect", source="secret", location="line:1", offset=0),
            call(8, "verify", citation={"source": "secret"}, text="secret"),
            request(9, "tools/call", name=[], arguments={}),
        ]
        replies = exchange(DEMO, *messages, request(10, "ping"))
        self.assertNotIn("secret", json.dumps(replies))
        self.assertEqual(
            [m["error"]["code"] for m in replies[:-1]],
            [-32700] * 5 + [-32600] * 2 + [-32601] + [-32602] * 7,
        )
        self.assertEqual(replies[-1]["result"], {})

    def test_excessive_results_never_truncate_evidence(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "inventory.json"
            line = "match" * 6000
            data = "\n".join([line] * 5 + ["x" * 33000])
            (path.parent / "visible.txt").write_bytes(data.encode())
            save(path, record("visible", data))
            full, page, long = exchange(
                path,
                call(2, "search", query="match"),
                call(3, "search", query="match", limit=1),
                call(4, "inspect", source="visible", location="line:6"),
            )
            for failure in (full, long):
                self.assertTrue(failure["result"]["isError"])
                self.assertNotIn(line, json.dumps(failure))
            self.assertEqual(page["result"]["structuredContent"]["items"][0]["text"], line)
