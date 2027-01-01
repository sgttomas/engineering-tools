"""Assign related source revisions together using only inventory metadata."""

import json
from collections.abc import Iterable
from hashlib import sha256

from .model import PARTITIONS, LibraryError, Source


def _groups(records: dict[str, Source]) -> Iterable[list[Source]]:
    """Join all links before filtering, including links through excluded records."""
    parent = {key: key for key in records}

    def root(key: str) -> str:
        # Iterative path compression also handles long chains of related sources.
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    families: dict[str, str] = {}
    digests: dict[str, str] = {}
    for source in records.values():
        key = source.id
        family_member = families.setdefault(source.family, key)
        parent[root(key)] = root(family_member)
        if source.sha256 is not None:
            duplicate = digests.setdefault(source.sha256.lower(), key)
            parent[root(key)] = root(duplicate)
        for related in source.related:
            if related not in records:
                raise LibraryError("Related source is missing from the inventory")
            parent[root(related)] = root(key)

    groups: dict[str, list[Source]] = {}
    for source in records.values():
        groups.setdefault(root(source.id), []).append(source)
    return groups.values()


def _choose(seed: str, anchor: str, allowed: set[str]) -> str:
    """Weight the permitted choices in the ratio 8 to 1 to 1."""
    slots = ("training",) * 8 + ("development", "evaluation")
    choices = [partition for partition in slots if partition in allowed]
    # Encode the two strings separately so their boundary is unambiguous.
    key = json.dumps([seed, anchor], separators=(",", ":")).encode("ascii")
    number = int.from_bytes(sha256(key).digest(), "big")
    return choices[number % len(choices)]


def plan(sources: Iterable[Source], *, seed: str = "0") -> dict[str, str]:
    """Assign eligible source IDs to training, development or evaluation.

    Family, declared links and matching digests connect sources transitively.
    Members with no partition permission are omitted. All remaining members of
    each group must share a permitted partition. Duplicate IDs, missing links
    and conflicting permissions raise LibraryError.

    The seed and smallest eligible ID choose a partition for each group.
    Weights apply per group. No split size or nonempty partition is guaranteed.
    """
    records: dict[str, Source] = {}
    for source in sources:
        if source.id in records:
            raise LibraryError("Duplicate source ID in the inventory")
        records[source.id] = source

    assignments: dict[str, str] = {}
    for group in _groups(records):
        eligible = []
        allowed = set(PARTITIONS)
        for source in group:
            if source.uses.isdisjoint(PARTITIONS):
                continue
            eligible.append(source.id)
            allowed.intersection_update(source.uses)
        if not eligible:
            continue
        if not allowed:
            raise LibraryError("Related sources have no permitted partition in common")
        partition = _choose(seed, min(eligible), allowed)
        assignments.update((key, partition) for key in eligible)
    return dict(sorted(assignments.items()))
