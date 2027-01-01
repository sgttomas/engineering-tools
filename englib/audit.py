"""Check question records against one pinned study and look for cross-partition overlap."""

from __future__ import annotations

import unicodedata
from collections import Counter
from itertools import combinations
from pathlib import Path

from .dataset import _checked
from .inventory import read_json
from .library import load
from .model import PARTITIONS, LibraryError, Source


def _literal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _words(text: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKC", text).casefold()
    # Treat punctuation as a separator. This is deliberately conservative for numbers.
    return tuple("".join(c if c.isalnum() else " " for c in text).split())


def _windows(tokens: tuple[str, ...], size: int):
    for i in range(len(tokens) - size + 1):
        yield tokens[i : i + size]


def _keys(record: dict):
    prompt, target = _words(record["question"]), _words(record["answer"])
    yield ("id", record["id"])
    yield ("question", prompt or _literal(record["question"]))
    yield ("answer", target or _literal(record["answer"]))
    # Flag long passages and keys copied into prompts, even with changed whitespace.
    for seq in (prompt, target):
        for segment in _windows(seq, 8):
            yield ("shared_span", segment)


def _matches(first, second):
    # Inverted index keeps IDs and content local. Return row numbers only.
    index = {}
    keys = set()
    symbols = {}
    for pos, record in enumerate(first, 1):
        for key in set(_keys(record)):
            index.setdefault(key, pos)
        answer = _words(record["answer"])
        if answer:
            keys.add(answer)
        else:
            symbols.setdefault(_literal(record["answer"]), pos)
    counts = Counter()
    samples = []
    for pos, record in enumerate(second, 1):
        seen = set()
        for key in _keys(record):
            kind = key[0]
            if key in index and kind not in seen:
                seen.add(kind)
                counts[kind] += 1
                if len(samples) < 20:
                    samples.append({"kind": kind, "first": index[key], "second": pos})
        # Smaller answers can appear directly in an unrelated-looking question.
        question = _words(record["question"])
        for length in range(1, 8):
            match = next((k for k in _windows(question, length) if k in keys), None)
            if match is not None:
                counts["answer_in_prompt"] += 1
                if len(samples) < 20:
                    samples.append(
                        {"kind": "answer_in_prompt", "first": index["answer", match], "second": pos}
                    )
                break
        else:
            # Symbol-only keys (for instance ±) have no alphanumeric tokens.
            literal = _literal(record["question"])
            match_pos = next((n for key, n in symbols.items() if key in literal), None)
            if match_pos is not None:
                counts["answer_in_prompt"] += 1
                if len(samples) < 20:
                    samples.append({"kind": "answer_in_prompt", "first": match_pos, "second": pos})
    return {"counts": dict(counts), "sample": samples}


def audit(root: Path, sources: tuple[Source, ...], groups: dict, *, seed: str = "0") -> dict:
    """Validate each record before comparing normalized excerpts, questions and identifiers."""
    if not {"training", "evaluation"} <= groups.keys() <= set(PARTITIONS):
        raise LibraryError("Provide training and evaluation records, optionally development")
    checked = {
        part: _checked(root, sources, groups[part], part, seed)
        for part in reversed(PARTITIONS)
        if part in groups
    }
    pairs = []
    for a, b in combinations(checked, 2):
        result = _matches(checked[a], checked[b])
        pairs.append({"first": a, "second": b, **result})
    return {
        "requires_review": any(p["counts"] for p in pairs),
        "records": {k: len(v) for k, v in checked.items()},
        "pairs": pairs,
    }


def _run(args):
    groups = {"training": read_json(args.training), "evaluation": read_json(args.evaluation)}
    if args.development is not None:
        groups["development"] = read_json(args.development)
    return audit(args.inventory.parent, load(args.inventory), groups, seed=args.seed)


def register(commands):
    description = "Check source eligibility and flag overlap with held-out questions and answers"
    sub = commands.add_parser("audit", help=description, description=description)
    for key in ("inventory", "training", "evaluation"):
        sub.add_argument(key, type=Path)
    sub.add_argument("--development", type=Path)
    sub.add_argument("--seed", default="0")
    sub.set_defaults(handler=_run)
