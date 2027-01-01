"""Strict local JSON inventory. Reading it never opens a source document."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, replace
from decimal import Decimal, DecimalException
from hashlib import sha256
from pathlib import Path

from .model import PARTITIONS, LibraryError, Source, StaleSourceError


def _unique(pairs: list[tuple]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise LibraryError("Duplicate JSON property")
    return record


def _reject_constant(_value: str) -> None:
    raise LibraryError("Invalid JSON number")


def _checked_float(token: str) -> float:
    # Do not turn distinct submitted actions into the same binary float before
    # comparing them. The calculation checker supplies its own Decimal parser.
    value = float(token)
    try:
        stated = Decimal(token)
        # Large floats can print as the original power of ten but compare
        # equal to a different, exact JSON integer.
        if math.isfinite(value) and Decimal(str(value)) == stated:
            if not value.is_integer() or int(value) == stated:
                return value
    except DecimalException:
        pass
    raise LibraryError("JSON number cannot be represented without changing its decimal value")


def read_json(path: Path, *, parse_float=_checked_float) -> object:
    try:
        return parse_json(path.read_bytes(), parse_float=parse_float)
    except OSError:
        raise LibraryError("Cannot read UTF-8 JSON input") from None


def parse_json(data: bytes, *, parse_float=_checked_float) -> object:
    """Parse exactly the bytes that passed any preceding fingerprint check."""
    try:
        return json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_reject_constant,
            parse_float=parse_float,
        )
    except LibraryError:
        raise
    except (OSError, ValueError, RecursionError):
        raise LibraryError("Cannot read UTF-8 JSON input") from None


def label(value: object) -> str:
    if not isinstance(value, str) or not value or value.strip() != value or not value.isprintable():
        raise LibraryError("Expected nonempty, printable text without surrounding whitespace")
    return value


def _identifiers(values: object) -> tuple[str, ...]:
    if not isinstance(values, list):
        raise LibraryError("Expected a list of strings")
    items = tuple(label(value) for value in values)
    if len(set(items)) != len(items):
        raise LibraryError("Duplicate value in list")
    return items


def _source(row: object) -> Source:
    required = {"id", "revision", "family"}
    optional = {"title", "uses", "related", "path", "sha256"}
    if not isinstance(row, dict) or not required <= row.keys() <= required | optional:
        raise LibraryError("Unexpected or missing source field")
    uses = frozenset(_identifiers(row.get("uses", [])))
    if uses.difference(PARTITIONS, {"search"}):
        raise LibraryError("Unknown source use")
    path = label(row["path"]) if "path" in row else None
    if path and (
        ":" in path or "\\" in path or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        raise LibraryError("Use a relative path within the inventory folder")
    digest = label(row["sha256"]) if "sha256" in row else None
    if digest and not re.fullmatch("[0-9a-f]{64}", digest):
        raise LibraryError("Expected a lowercase SHA-256 fingerprint")
    return Source(
        id=label(row["id"]),
        revision=label(row["revision"]),
        family=label(row["family"]),
        uses=uses,
        related=_identifiers(row.get("related", [])),
        title=label(row["title"]) if "title" in row else None,
        path=path,
        sha256=digest,
    )


def parse_inventory(data: object) -> tuple[Source, ...]:
    """Accept the same versioned mapping from a file or an external catalogue adapter."""
    if not isinstance(data, dict) or data.keys() != {"version", "sources"}:
        raise LibraryError("Expected version and sources")
    if type(data["version"]) is not int or data["version"] != 1:
        raise LibraryError("Unsupported inventory version")
    if not isinstance(data["sources"], list):
        raise LibraryError("Expected a list of sources")
    sources = []
    for index, row in enumerate(data["sources"], start=1):
        try:
            sources.append(_source(row))
        except LibraryError as exc:
            raise LibraryError(f"Source {index}: {exc}") from exc
    ids = {s.id for s in sources}
    if len(ids) != len(sources):
        raise LibraryError("Duplicate source ID")
    if any(s.id in s.related or not ids.issuperset(s.related) for s in sources):
        raise LibraryError("Related must reference other source IDs in this inventory")
    paths = [s.path for s in sources if s.path]
    if len(paths) != len(set(paths)):
        raise LibraryError("Use one source record per local path")
    return tuple(sources)


def to_inventory(sources: tuple[Source, ...]) -> dict:
    rows = []
    for source in sources:
        row = {k: v for k, v in asdict(source).items() if v is not None}
        row["uses"] = sorted(source.uses)
        row["related"] = list(source.related)
        rows.append(row)
    return {"version": 1, "sources": rows}


def _read_file(root: Path, source: Source, *, max_bytes: int | None = None) -> bytes:
    if not source.uses or source.path is None:
        raise LibraryError("Source is excluded or lacks a local file")
    try:
        base = root.resolve(strict=True)
        path = base
        for part in source.path.split("/"):
            path = path / part
            if path.is_symlink():
                raise LibraryError("Source paths cannot use symbolic links")
        if not path.resolve(strict=True).is_relative_to(base) or not path.is_file():
            raise LibraryError("Expected an ordinary file inside the inventory folder")
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 1):
            raise LibraryError("Expected a positive file size limit")
        with path.open("rb") as stream:
            data = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
        if max_bytes is not None and len(data) > max_bytes:
            raise LibraryError("Source file exceeds the size limit")
    except (OSError, RuntimeError):
        raise LibraryError("Cannot open a local source file") from None
    if source.sha256 and sha256(data).hexdigest() != source.sha256:
        raise StaleSourceError("Source bytes changed. Review the revision and fingerprint")
    return data


def read_pinned(root: Path, source: Source, *, max_bytes: int | None = None) -> bytes:
    if not source.sha256:
        raise LibraryError("Pin the source fingerprint before reading evidence")
    return _read_file(root, source, max_bytes=max_bytes)


def pin(root: Path, sources: tuple[Source, ...]) -> tuple[Source, ...]:
    """Calculate missing fingerprints, checking existing pins without replacing them."""
    result = []
    for source in sources:
        if source.path and source.uses:
            data = _read_file(root, source)
            source = replace(source, sha256=sha256(data).hexdigest())
        result.append(source)
    return tuple(result)


def separate_files(root: Path, sources: tuple[Source, ...], *paths: Path) -> None:
    """A side input must not double as an inventoried source, even under another name.

    Compare local file identities before opening side inputs. Keep the inventory
    and its directory stable for the duration of each operation.
    """
    if not paths:
        return
    names = set()
    identities = set()
    try:
        for path in paths:
            names.add(path.resolve())
            if path.exists() and path.is_file():
                info = path.stat()
                identities.add((info.st_dev, info.st_ino))
        for source in sources:
            if source.path is None:
                continue
            candidate = root / source.path
            if candidate.resolve() in names:
                raise LibraryError("Use separate files for sources and auxiliary inputs")
            if identities and candidate.is_file():
                info = candidate.stat()
                if (info.st_dev, info.st_ino) in identities:
                    raise LibraryError("An auxiliary file aliases an inventoried source")
    except (RuntimeError, OSError):
        raise LibraryError("Unable to check local file identities") from None
