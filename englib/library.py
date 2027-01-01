"""Resolve evidence at a stable location without a server or persistent index."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .inventory import label, parse_inventory, read_json, read_pinned
from .model import PARTITIONS, LibraryError, Passage, Source
from .readers import extract


def load(path: Path) -> tuple[Source, ...]:
    return parse_inventory(read_json(path))


def inspect(sources: Iterable[Source]) -> dict:
    """Count declared permissions and file coverage without revealing identifiers."""
    records = tuple(sources)
    return {
        "sources": len(records),
        "families": len({s.family for s in records}),
        "excluded": sum(not s.uses for s in records),
        "without_file": sum(s.path is None for s in records),
        "without_pin": sum(s.sha256 is None for s in records),
        "permitted": {use: sum(use in s.uses for s in records) for use in ("search", *PARTITIONS)},
    }


def citation(source: Source, location: str) -> dict:
    return {
        "source": source.id,
        "revision": source.revision,
        "location": location,
        "sha256": source.sha256,
    }


def _passages(root: Path, source: Source) -> list[Passage]:
    data = read_pinned(root, source)
    return extract(Path(source.path).suffix, data)


def search(root: Path, sources: Iterable[Source], query: str) -> list[dict]:
    """Find a literal substring within one passage. The original text stays intact."""
    needle = query.casefold()
    if not needle.strip():
        raise LibraryError("Provide a nonblank search phrase")
    results = []
    for source in sources:
        if "search" not in source.uses:
            continue
        for item in _passages(root, source):
            if needle in item.text.casefold():
                results.append({"citation": citation(source, item.location), "text": item.text})
    return results


class Evidence:
    """Resolve citations only against sources permitted for one operation."""

    def __init__(self, root: Path, permitted: Iterable[Source]):
        self.root = root
        self.permitted = {s.id: s for s in permitted}
        self._texts: dict[str, dict[str, str]] = {}

    def check(self, ref: object, text: object) -> None:
        if not isinstance(ref, dict) or ref.keys() != {"source", "revision", "location", "sha256"}:
            raise LibraryError("Expected one complete citation")
        key = label(ref["source"])
        source = self.permitted.get(key)
        if source is None:
            raise LibraryError("Source is unknown or outside the requested use")
        # Locations are produced by the reader and can include arbitrary sheet
        # names. Preserve their exact spelling, including nonbreaking spaces.
        location = ref["location"]
        if not isinstance(location, str) or not location.strip():
            raise LibraryError("Expected a nonempty citation location")
        if ref != citation(source, location):
            raise LibraryError("Citation references a different source version")
        if key not in self._texts:
            self._texts[key] = {p.location: p.text for p in _passages(self.root, source)}
        actual = self._texts[key].get(location)
        if actual is None or text != actual:
            raise LibraryError("Text does not match the cited location exactly")


def verify(root: Path, sources: Iterable[Source], results: object) -> dict:
    """Replay a nonempty set of search hits, with no source text in the outcome."""
    if not isinstance(results, list) or not results:
        raise LibraryError("Expected a nonempty list of search hits")
    evidence = Evidence(root, (s for s in sources if "search" in s.uses))
    for row in results:
        if not isinstance(row, dict) or row.keys() != {"citation", "text"}:
            raise LibraryError("Expected citation and text")
        evidence.check(row["citation"], row["text"])
    return {"matched": len(results)}
