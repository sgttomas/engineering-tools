"""Offline concept search, inventory relationships and held-out retrieval scoring."""

from __future__ import annotations

import argparse
import math
import re
import unicodedata
from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from pathlib import Path

from . import dataset, library
from .inventory import label, read_json
from .model import LibraryError, Source

_DEFAULT_CONCEPTS = {
    "begin": ["start", "commence"],
    "check": ["verify", "inspect"],
    "color": ["colour", "hue"],
    "decrease": ["reduce", "lower"],
    "document": ["file"],
    "end": ["finish"],
    "increase": ["raise"],
    "label": ["tag"],
    "record": ["log"],
    "remove": ["delete"],
    "repair": ["fix", "mend"],
    "size": ["dimensions"],
}


def _positive(value: int) -> None:
    if type(value) is not int or value < 1:
        raise LibraryError("Expected a positive integer")


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text.casefold())))


class _Vocabulary:
    """Map the longest matching phrase at each position to a single term."""

    def __init__(self, concepts: dict | None):
        if concepts is None:
            concepts = _DEFAULT_CONCEPTS
        if not isinstance(concepts, dict):
            raise LibraryError("Expected a concept map")
        self.names = {}
        lengths = defaultdict(set)
        for name, aliases in concepts.items():
            if not isinstance(aliases, list) or not aliases:
                raise LibraryError("Expected a nonempty list of aliases for each concept")
            canonical = " ".join(_words(label(name)))
            for phrase in [name, *aliases]:
                words = _words(label(phrase))
                if not words or words in self.names:
                    raise LibraryError("Empty or repeated normalized concept phrase")
                self.names[words] = canonical
                lengths[words[0]].add(len(words))
        self.sizes = {word: sorted(sizes, reverse=True) for word, sizes in lengths.items()}

    def terms(self, text: str) -> list[str]:
        words = _words(text)
        result = []
        i = 0
        while i < len(words):
            for size in self.sizes.get(words[i], ()):
                phrase = words[i : i + size]
                if len(phrase) == size and phrase in self.names:
                    result.append(self.names[phrase])
                    i += size
                    break
            else:
                result.append(words[i])
                i += 1
        return result


def _corpus(root: Path, sources: Iterable[Source]) -> list[dict]:
    return [
        {"citation": library.citation(source, passage.location), "text": passage.text}
        for source in sources
        if "search" in source.uses
        for passage in library._passages(root, source)
    ]


class _BM25:
    """Robertson BM25 over passages with a positive inverse document frequency."""

    def __init__(self, corpus: list[dict], vocabulary: _Vocabulary):
        self.corpus = corpus
        self.vocabulary = vocabulary
        self.counts = [Counter(vocabulary.terms(hit["text"])) for hit in corpus]
        self.lengths = [counts.total() for counts in self.counts]
        self.average = sum(self.lengths) / max(1, len(corpus)) or 1
        frequencies = Counter(term for counts in self.counts for term in counts)
        self.idf = {
            term: math.log1p((len(corpus) - df + 0.5) / (df + 0.5))
            for term, df in frequencies.items()
        }

    def search(self, query: str, limit: int) -> list[dict]:
        terms = set(self.vocabulary.terms(query))
        if not terms:
            raise LibraryError("Expected at least one search term")
        results = []
        k1, b = 1.2, 0.75
        for hit, counts, length in zip(self.corpus, self.counts, self.lengths, strict=True):
            matched = sorted(terms.intersection(counts))
            if matched:
                norm = k1 * (1 - b + b * length / self.average)
                score = sum(
                    self.idf[t] * (k1 + 1) * counts[t] / (counts[t] + norm) for t in matched
                )
                results.append(hit | {"score": score, "matched_terms": matched})
        return sorted(results, key=lambda h: (-h["score"], h["citation"]["source"]))[:limit]


def semantic(
    root: Path,
    sources: Iterable[Source],
    query: str,
    *,
    limit: int = 10,
    concepts: dict | None = None,
) -> list[dict]:
    """Rank searchable passages by BM25 after mapping aliases to shared concepts."""
    _positive(limit)
    if not isinstance(query, str) or not _words(query):
        raise LibraryError("Expected at least one search term")
    vocabulary = _Vocabulary(concepts)
    return _BM25(_corpus(root, sources), vocabulary).search(query, limit)


def _visible(sources: Iterable[Source], source_id: str) -> dict[str, Source]:
    records = {s.id: s for s in sources if "search" in s.uses}
    if label(source_id) not in records:
        raise LibraryError("Source is unknown or outside the requested use")
    return records


def related(sources: Iterable[Source], source_id: str, *, depth: int = 1) -> dict:
    """Follow visible undirected links and shared families or declared fingerprints."""
    _positive(depth)
    records = _visible(sources, source_id)
    families = defaultdict(set)
    digests = defaultdict(set)
    links = defaultdict(set)
    for source in records.values():
        families[source.family].add(source.id)
        if source.sha256:
            digests[source.sha256].add(source.id)
        for other in source.related:
            if other in records:
                links[source.id].add(other)
                links[other].add(source.id)

    distance = {source_id: 0}
    queue = deque([source_id])
    edges = set()
    while queue:
        key = queue.popleft()
        source = records[key]
        for kind, neighbors in (
            ("related", links[key]),
            ("family", families[source.family]),
            ("same_bytes", digests.get(source.sha256, ())),
        ):
            for other in neighbors:
                if other not in distance and distance[key] < depth:
                    distance[other] = distance[key] + 1
                    queue.append(other)
                if other != key and other in distance:
                    edges.add((min(key, other), max(key, other), kind))
    return {
        "nodes": [
            {"source": key, "revision": records[key].revision, "distance": d}
            for key, d in sorted(distance.items(), key=lambda item: (item[1], item[0]))
        ],
        "edges": [{"from": a, "to": b, "kind": kind} for a, b, kind in sorted(edges)],
    }


def section(
    root: Path, sources: Iterable[Source], source_id: str, location: str, *, radius: int = 1
) -> list[dict]:
    """Resolve a location and nearby passages in the reader's extraction order."""
    if type(radius) is not int or radius < 0:
        raise LibraryError("Expected a nonnegative passage radius")
    source = _visible(sources, source_id)[source_id]
    hits = _corpus(root, [source])
    for i, hit in enumerate(hits):
        if hit["citation"]["location"] == location:
            return hits[max(0, i - radius) : i + radius + 1]
    raise LibraryError("Unknown passage location")


def benchmark(
    root: Path,
    sources: Iterable[Source],
    rows: object,
    *,
    k: int = 10,
    seed: str = "0",
    concepts: dict | None = None,
) -> dict:
    """Compare retrieval modes on checked keys, returning only aggregate metrics."""
    _positive(k)
    vocabulary = _Vocabulary(concepts)
    sources = tuple(sources)
    allocation = dataset.assignments(sources, label(seed))
    permitted = {
        s.id: s for s in sources if allocation.get(s.id) == "evaluation" and "search" in s.uses
    }
    # The dataset checker requires evaluation permission alone. Enforce the
    # additional search boundary on every reference before it can open a file.
    if not isinstance(rows, list) or not rows:
        raise LibraryError("Expected a nonempty evaluation key")
    for row in rows:
        ref = row.get("citation") if isinstance(row, dict) else None
        if not isinstance(ref, dict) or label(ref.get("source")) not in permitted:
            raise LibraryError("Expected a searchable evaluation citation")
    checked = dataset._checked(root, sources, rows, "evaluation", seed)
    corpus = _corpus(root, permitted.values())

    def literal(query: str, limit: int) -> list[dict]:
        needle = query.casefold()
        return [hit for hit in corpus if needle in hit["text"].casefold()][:limit]

    modes = {
        "literal": literal,
        "lexical": _BM25(corpus, _Vocabulary({})).search,
        "semantic": _BM25(corpus, vocabulary).search,
    }
    result = {}
    for name, retrieve in modes.items():
        ranks = []
        for key in checked:
            candidates = retrieve(key["question"], k)
            for rank, hit in enumerate(candidates, 1):
                if hit["citation"] == key["citations"][0]:
                    ranks.append(rank)
                    break
        result[name] = {
            "hits": len(ranks),
            "hit_at_k": len(ranks) / len(checked),
            "mrr_at_k": sum(1 / rank for rank in ranks) / len(checked),
        }
    return {"queries": len(checked), "k": k, "modes": result}


def _integer(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected an integer") from None


def _run(args: argparse.Namespace) -> object:
    sources = library.load(args.inventory)
    root = args.inventory.parent
    if args.command == "related":
        graph = related(sources, args.source, depth=args.depth)
        if args.location is not None:
            graph["passages"] = section(
                root,
                sources,
                args.source,
                args.location,
                radius=1 if args.radius is None else args.radius,
            )
        elif args.radius is not None:
            raise LibraryError("A passage radius requires a location")
        return graph
    concepts = None
    if args.concepts is not None:
        concepts = read_json(args.concepts)
        if not isinstance(concepts, dict):
            raise LibraryError("Expected a concept map")
    if args.command == "semantic":
        return semantic(root, sources, args.query, limit=args.limit, concepts=concepts)
    return benchmark(
        root, sources, read_json(args.questions), k=args.k, seed=args.seed, concepts=concepts
    )


def register(commands) -> None:
    for name, help_text in (
        ("semantic", "Rank searchable passages using concept aliases and BM25"),
        ("related", "Follow searchable revisions and links, optionally around a location"),
        ("benchmark", "Compare literal, lexical and concept retrieval on held-out queries"),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(handler=_run)
        sub.add_argument("inventory", type=Path)
        if name == "related":
            sub.add_argument("source", help="Searchable source ID")
            sub.add_argument("--depth", type=_integer, default=1, help="Maximum hops (default 1)")
            sub.add_argument("--location", help="Exact passage location within this source")
            sub.add_argument("--radius", type=_integer, help="Passages on each side (default 1)")
            continue
        sub.add_argument("--concepts", type=Path, help="Replace built-in aliases with a JSON map")
        if name == "semantic":
            sub.add_argument("query")
            sub.add_argument("--limit", type=_integer, default=10, help="Maximum hits (default 10)")
        else:
            sub.add_argument("questions", type=Path, help="Private evaluation key")
            sub.add_argument("--seed", default="0", help="Use the study split seed")
            sub.add_argument("--k", type=_integer, default=10, help="Rank cutoff (default 10)")
