"""Replay two readings of a delimited original and examine a scoped decision history."""

from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path

from .generation import _identity
from .inventory import label, read_json
from .library import _passages, citation, load
from .model import LibraryError, Source
from .quality import _cells
from .readers import _column

_LOCATION = re.compile(r"cell:([A-Z]+)([1-9][0-9]*)")


def _digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode("ascii")).hexdigest()


def _fingerprint(value: object) -> str:
    if not re.fullmatch("[0-9a-f]{64}", label(value)):
        raise LibraryError("Expected a lowercase SHA-256 fingerprint")
    return value


def _position(location: object) -> tuple[str, str]:
    match = _LOCATION.fullmatch(label(location))
    if not match:
        raise LibraryError("Expected an exact cell location")
    return match.groups()


def _reading(record: object) -> dict[str, str]:
    if not isinstance(record, dict) or record.keys() != {"id", "reader", "cells"}:
        raise LibraryError("Expected a reading ID, reader and hand-entered cells")
    label(record["id"])
    label(record["reader"])
    cells, _, _ = _cells({"cells": record["cells"]})
    return {f"cell:{_column(col)}{row}": text for (row, col), text in cells.items()}


def _history(records: object, case: dict) -> list[dict]:
    """Import order is immaterial. Copies retain their original ID and sequence."""
    if not isinstance(records, list):
        raise LibraryError("Expected an array of decisions")
    fields = {
        "id",
        "subject",
        "purpose",
        "sequence",
        "basis_sha256",
        "reviewer",
        "decision",
        "reason",
    }
    seen, ordered = {}, {}
    for event in records:
        if not isinstance(event, dict) or event.keys() != fields:
            raise LibraryError("Expected a complete decision")
        for field in fields - {"sequence"}:
            label(event[field])
        _fingerprint(event["basis_sha256"])
        if event["decision"] not in ("approved", "withdrawn", "unresolved"):
            raise LibraryError("Unknown decision")
        seq = event["sequence"]
        if type(seq) is not int or seq < 1:
            raise LibraryError("Expected a positive decision sequence")
        if seen.setdefault(event["id"], event) != event:
            raise LibraryError("Conflicting copies of one decision")
        if event["subject"] == case["subject"] and event["purpose"] == case["purpose"]:
            if ordered.setdefault(seq, event) != event:
                raise LibraryError("Ambiguous decision order")
    return [ordered[k] for k in sorted(ordered)]


def table_review(
    root: Path,
    sources: tuple[Source, ...],
    case: object,
    history: object,
    *,
    current_history_sha256: str | None = None,
) -> dict:
    """Check an exact record against a separately trusted history for the same use."""
    fields = {"subject", "purpose", "citation", "value", "context", "first", "second", "unresolved"}
    if not isinstance(case, dict) or case.keys() != fields:
        raise LibraryError("Expected a complete table review case")
    label(case["subject"])
    label(case["purpose"])
    ref = case["citation"]
    if not isinstance(ref, dict) or "source" not in ref or "location" not in ref:
        raise LibraryError("Expected a cell citation")
    location = ref["location"]
    column, row = _position(location)
    source = next((s for s in sources if s.id == ref["source"]), None)
    if (
        not source
        or "search" not in source.uses
        or not source.path
        or Path(source.path).suffix.lower() not in (".csv", ".tsv")
        or ref != citation(source, location)
    ):
        raise LibraryError("Expected an exact citation for a searchable CSV or TSV")
    original = {p.location: p.text for p in _passages(root, source)}
    first, second = _reading(case["first"]), _reading(case["second"])
    if case["first"]["id"] == case["second"]["id"]:
        raise LibraryError("Supply distinct reading IDs")
    readers = {_identity(case[side]["reader"]) for side in ("first", "second")}
    if not isinstance(case["unresolved"], list):
        raise LibraryError("List any unresolved issues")
    for issue in case["unresolved"]:
        label(issue)

    # Whole-table comparisons catch shared moves and missing headings or notes.
    def differences(a, b):
        return sorted(key for key in a.keys() | b.keys() if a.get(key) != b.get(key))

    mismatches = {
        "between_readers": differences(first, second),
        "first_vs_original": differences(first, original),
        "second_vs_original": differences(second, original),
    }
    holds = []
    if any(mismatches.values()):
        holds.append("reading_mismatch")
    if len(readers) != 2:
        holds.append("same_reader")
    if case["unresolved"]:
        holds.append("unresolved")
    if not isinstance(case["value"], str) or not case["value"].strip():
        raise LibraryError("Expected the literal nonblank value")
    if original.get(location) != case["value"]:
        holds.append("value_mismatch")
    context = case["context"]
    if not isinstance(context, dict) or location in context:
        raise LibraryError("Supply context cells separately from the target")
    positions = [_position(key) for key in context]
    if not any(r == row for _, r in positions) or not any(c == column for c, _ in positions):
        holds.append("missing_row_or_column_context")
    for text in context.values():
        if not isinstance(text, str) or not text.strip():
            raise LibraryError("Expected nonblank context text")
    if any(original.get(key) != text for key, text in context.items()):
        holds.append("context_mismatch")

    basis = _digest(case)
    events = _history(history, case)
    history_hash = _digest(events)
    if current_history_sha256 is None or _fingerprint(current_history_sha256) != history_hash:
        holds.append("history_not_confirmed")
    if not events:
        holds.append("no_decision")
    else:
        latest = events[-1]
        if latest["basis_sha256"] != basis:
            holds.append("changed_evidence")
        if latest["decision"] != "approved":
            holds.append(latest["decision"] + "_decision")
        elif _identity(latest["reviewer"]) in readers:
            holds.append("reviewer_is_reader")
    return {
        "basis_sha256": basis,
        "history_sha256": history_hash,
        "differences": mismatches,
        "unresolved_count": len(case["unresolved"]),
        "decisions": [
            {
                "id": event["id"],
                "sequence": event["sequence"],
                "decision": event["decision"],
                "matches_basis": event["basis_sha256"] == basis,
            }
            for event in events
        ],
        "holds": holds,
        "matches_current_approval": not holds,
        "applicability_assessed_by_tool": False,
    }


def _handle(args):
    pins = args.current_history_sha256 or []
    if len(pins) > 1:
        raise LibraryError("Supply only one current history digest")
    return table_review(
        args.inventory.parent,
        load(args.inventory),
        read_json(args.case),
        read_json(args.history),
        current_history_sha256=pins[0] if pins else None,
    )


def register(commands):
    description = "Compare two readings with an original CSV or TSV and check decision history"
    sub = commands.add_parser(
        "table-review", help=description, description=description, allow_abbrev=False
    )
    for field in ("inventory", "case", "history"):
        sub.add_argument(field, type=Path)
    sub.add_argument(
        "--current-history-sha256",
        action="append",
        help="Independently trusted current history digest",
    )
    sub.set_defaults(handler=_handle)
