"""Explain local classifications, edition relationships and evidence coverage."""

import re
from collections import defaultdict
from collections.abc import Iterable
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .inventory import label, read_json, read_pinned
from .library import _passages, citation, load
from .model import LibraryError, Source, StaleSourceError
from .readers import extract

_DIMENSIONS = ("document_type", "discipline", "topic")
_ABSENT = object()


def _permitted(sources: Iterable[Source]) -> dict[str, Source]:
    records = {}
    for source in sources:
        if source.id in records:
            raise LibraryError("Duplicate source ID")
        records[source.id] = source
    return {key: s for key, s in records.items() if "search" in s.uses}


def _rules(rules: object) -> list[tuple[str, str, str]]:
    if not isinstance(rules, dict) or not rules or rules.keys() - set(_DIMENSIONS):
        raise LibraryError("Expected rules for document_type, discipline or topic")
    result = []
    for dimension, categories in rules.items():
        if not isinstance(categories, dict) or not categories:
            raise LibraryError("Expected a nonempty mapping from labels to terms")
        for category, terms in categories.items():
            label(category)
            if not isinstance(terms, list) or not terms:
                raise LibraryError("Expected a nonempty list of terms")
            if len({label(term).casefold() for term in terms}) != len(terms):
                raise LibraryError("Repeated term within a category")
            result.extend((dimension, category, term) for term in terms)
    return result


def classify(root: Path, sources: Iterable[Source], rules: object) -> list[dict]:
    """Return every matching rule and citation, leaving unmatched dimensions unknown."""
    terms = _rules(rules)
    result = []
    for source in _permitted(sources).values():
        matches = []
        found = set()
        for passage in _passages(root, source):
            text = passage.text.casefold()
            for dimension, category, term in terms:
                if term.casefold() in text:
                    found.add(dimension)
                    matches.append(
                        {
                            "dimension": dimension,
                            "label": category,
                            "term": term,
                            "citation": citation(source, passage.location),
                        }
                    )
        result.append(
            {
                "source": source.id,
                "revision": source.revision,
                "matches": matches,
                "unknown": [d for d in _DIMENSIONS if d not in found],
            }
        )
    return result


def _nonblank(value: object) -> str:
    # Spreadsheet locations can contain nonbreaking spaces. Preserve them exactly.
    if not isinstance(value, str) or not value.strip():
        raise LibraryError("Expected a nonblank string")
    return value


def _declarations(data: object, permitted: dict[str, Source]) -> dict[str, set[str]]:
    if not isinstance(data, dict) or data.keys() - permitted.keys():
        raise LibraryError("Expected a mapping keyed by search-permitted source IDs")
    declarations = {}
    for key, values in data.items():
        if not isinstance(values, list) or not values:
            raise LibraryError("Expected a nonempty list of declarations")
        declarations[key] = {_nonblank(value) for value in values}
        if len(declarations[key]) != len(values):
            raise LibraryError("Repeated declaration")
    return declarations


def revisions(root: Path, sources: Iterable[Source], supersedes: object = _ABSENT) -> dict:
    """Group editions and checked copies. Only declared links establish succession."""
    permitted = _permitted(sources)
    links = _declarations({} if supersedes is _ABSENT else supersedes, permitted)
    successors = defaultdict(list)
    for newer, older_ids in links.items():
        for older in older_ids:
            if older not in permitted or permitted[newer].family != permitted[older].family:
                raise LibraryError("Supersession requires search-permitted editions in one family")
            successors[older].append(newer)
    try:
        TopologicalSorter(links).prepare()
    except CycleError:
        raise LibraryError("Supersession links contain a cycle") from None

    families = defaultdict(list)
    copies = defaultdict(list)
    for source in permitted.values():
        checked = bool(source.path and source.sha256)
        if checked:
            read_pinned(root, source)
            copies[source.sha256].append(source.id)
        families[source.family].append(
            {
                "source": source.id,
                "revision": source.revision,
                "superseded_by": successors[source.id],
                "bytes_checked": checked,
            }
        )
    return {
        "families": dict(families),
        "exact_duplicates": [ids for ids in copies.values() if len(ids) > 1],
    }


def _hits(data: object, permitted: dict[str, Source]) -> dict[tuple[str, str], dict]:
    if not isinstance(data, list):
        raise LibraryError("Expected a list of search hits")
    result = {}
    for hit in data:
        if not isinstance(hit, dict) or hit.keys() != {"citation", "text"}:
            raise LibraryError("Expected citation and text")
        ref = hit["citation"]
        if not isinstance(ref, dict) or ref.keys() != {"source", "revision", "location", "sha256"}:
            raise LibraryError("Expected a complete citation")
        source = label(ref["source"])
        key = (source, _nonblank(ref["location"]))
        if source not in permitted or key in result:
            raise LibraryError("Expected unique hits from search-permitted sources")
        _nonblank(hit["text"])
        label(ref["revision"])
        if not re.fullmatch("[0-9a-f]{64}", label(ref["sha256"])):
            raise LibraryError("Expected a lowercase SHA-256 fingerprint")
        result[key] = hit
    return result


def _read(root: Path, source: Source) -> tuple[str, dict[str, str]]:
    if not source.path:
        return "missing", {}
    if not source.sha256:
        return "unpinned", {}
    try:
        data = read_pinned(root, source)
    except StaleSourceError:
        return "stale", {}
    except LibraryError:
        return "missing", {}
    try:
        passages = extract(Path(source.path).suffix, data)
    except LibraryError:
        return "unreadable", {}
    return "readable", {p.location: p.text for p in passages}


def coverage(
    root: Path,
    sources: Iterable[Source],
    *,
    locations: object = _ABSENT,
    hits: object = _ABSENT,
) -> dict:
    """Count source availability and exact hit matches, returning no source details."""
    records = tuple(sources)
    permitted = _permitted(records)
    declared = None if locations is _ABSENT else _declarations(locations, permitted)
    saved = _hits([] if hits is _ABSENT else hits, permitted)
    if declared is not None and any(loc not in declared.get(s, ()) for s, loc in saved):
        raise LibraryError("Hit outside the declared locations")

    counts = dict.fromkeys(("missing", "unpinned", "stale", "unreadable", "readable"), 0)
    places = counts.copy()
    verified = 0
    for source in permitted.values():
        status, texts = _read(root, source)
        counts[status] += 1
        wanted = texts if declared is None else declared.get(source.id, ())
        if status != "readable":
            places[status] += len(wanted)
            continue
        for location in wanted:
            if location not in texts:
                places["missing"] += 1
                continue
            places["readable"] += 1
            hit = saved.get((source.id, location))
            # Compare against the same extraction counted above, even if a file changes.
            if (
                hit
                and hit["citation"] == citation(source, location)
                and hit["text"] == texts[location]
            ):
                verified += 1

    return {
        "sources": counts | {"total": len(records), "excluded": len(records) - len(permitted)},
        "scope": "extracted" if declared is None else "declared",
        "locations": places
        | {
            "total": sum(places.values()),
            "verified": verified,
            "unverified": places["readable"] - verified,
        },
        "unmatched_hits": len(saved) - verified,
    }


def _run(args):
    sources = load(args.inventory)
    root = args.inventory.parent
    if args.command == "classify":
        return classify(root, sources, read_json(args.rules))
    if args.command == "revisions":
        links = read_json(args.supersedes) if args.supersedes else _ABSENT
        return revisions(root, sources, links)
    return coverage(
        root,
        sources,
        locations=read_json(args.locations) if args.locations else _ABSENT,
        hits=read_json(args.hits) if args.hits else _ABSENT,
    )


def register(commands):
    for name, description in (
        ("classify", "Apply literal classification rules to pinned searchable passages"),
        ("revisions", "Group editions, identify checked copies and show explicit succession"),
        ("coverage", "Count available sources, readable locations and reproducible hits"),
    ):
        sub = commands.add_parser(name, help=description, description=description)
        sub.add_argument("inventory", type=Path)
        if name == "classify":
            sub.add_argument("rules", type=Path, help="JSON labels and terms by dimension")
        elif name == "revisions":
            sub.add_argument("--supersedes", type=Path, help="JSON newer ID to older IDs")
        else:
            sub.add_argument("--locations", type=Path, help="JSON source IDs to expected locations")
            sub.add_argument("--hits", type=Path, help="Saved JSON search results")
        sub.set_defaults(handler=_run)
