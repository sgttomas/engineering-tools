"""Local table reconstruction, reading comparisons and sampling for source review."""

from __future__ import annotations

import json
import math
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import pairwise, zip_longest
from pathlib import Path

from .inventory import label, read_json
from .model import LibraryError
from .ocr import word_flags

_NO_OBSERVATIONS = object()
_OCR = {"citation", "width", "height", "text", "words", "flags"}
_WORD = {"text", "left", "top", "width", "height", "confidence"}


def _integer(value: object, minimum: int = 1) -> bool:
    return type(value) is int and value >= minimum


def _flags(value: object) -> None:
    if not isinstance(value, list):
        raise LibraryError("Expected an array of flags")
    for flag in value:
        label(flag)


def _words(data: object) -> list[dict]:
    if not isinstance(data, dict) or data.keys() not in ({"words"}, _OCR):
        raise LibraryError("Expected words or one complete OCR reading")
    if not isinstance(data["words"], list):
        raise LibraryError("Expected an array of word boxes")
    full = "citation" in data
    if not full and not data["words"]:
        raise LibraryError("Provide at least one word box or a complete OCR reading")
    if full:
        ref = data["citation"]
        if not isinstance(ref, dict) or ref.keys() != {"source", "revision", "location", "sha256"}:
            raise LibraryError("Expected one complete citation")
        for value in ref.values():
            label(value)
        if not re.fullmatch("[a-f0-9]{64}", ref["sha256"]):
            raise LibraryError("Expected a lowercase SHA-256 fingerprint")
        if not _integer(data["width"]) or not _integer(data["height"]):
            raise LibraryError("Invalid page dimensions")
        _flags(data["flags"])
        if ("no_words" in data["flags"]) != (not data["words"]):
            raise LibraryError("OCR flags disagree with the word list")
    fields = _WORD | {"line", "order", "flags"} if full else _WORD
    line = 1
    text = []
    for i, word in enumerate(data["words"], 1):
        if not isinstance(word, dict) or word.keys() != fields:
            raise LibraryError("Unexpected or missing word field")
        if (
            not isinstance(word["text"], str)
            or not word["text"].strip()
            or not word["text"].isprintable()
        ):
            raise LibraryError("Expected printable word text")
        score = word["confidence"]
        if type(score) not in (int, float) or not 0 <= score <= 100:
            raise LibraryError("Expected word confidence between zero and one hundred")
        for axis, extent in (("left", "width"), ("top", "height")):
            if not _integer(word[axis], 0) or not _integer(word[extent]):
                raise LibraryError("Invalid word box")
            if full and word[axis] + word[extent] > data[extent]:
                raise LibraryError("Word box outside the page")
        if full:
            _flags(word["flags"])
            if not set(word_flags(word["text"], score)) <= set(word["flags"]) <= set(data["flags"]):
                raise LibraryError("Missing required OCR word or page warnings")
            if (
                not _integer(word["order"])
                or word["order"] != i
                or not _integer(word["line"], line)
                or word["line"] > line + (i > 1)
            ):
                raise LibraryError("Invalid reading order")
            if i > 1:
                text.append("\n" if word["line"] != line else " ")
            line = word["line"]
            text.append(word["text"])
    if full and "".join(text) != data["text"]:
        raise LibraryError("OCR text disagrees with the word list")
    return data["words"]


def _anchors(words: list[dict], axis: str, extent: str) -> list[int]:
    # Each cluster must still share a pixel. A tall or wide box alone
    # cannot bridge two disjoint clusters into one.
    anchors = []
    end = 0
    for word in sorted(words, key=lambda w: w[axis]):
        start = word[axis]
        stop = start + word[extent]
        if start >= end:
            end = stop
            anchors.append(0)
        else:
            end = min(end, stop)
        anchors[-1] = (start + end - 1) // 2
    return anchors


def _place(anchors: list[int], start: int, length: int) -> int | None:
    i = bisect_left(anchors, start)
    if bisect_left(anchors, start + length) == i + 1:
        return i + 1
    return None


def table(reading: object, *, columns: list[int] | None = None) -> dict:
    """Group word boxes by shared pixels, or use explicit left-to-right column edges."""
    words = _words(reading)
    if columns is not None and (
        not isinstance(columns, list)
        or len(columns) < 2
        or not all(_integer(x, 0) for x in columns)
        or any(a >= b for a, b in pairwise(columns))
    ):
        raise LibraryError("Supply increasing nonnegative pixel edges, including both outer edges")
    rows = _anchors(words, "top", "height")
    horizontal = _anchors(words, "left", "width") if columns is None else []
    groups = defaultdict(list)
    unplaced = []
    for i, word in enumerate(words, 1):
        row = _place(rows, word["top"], word["height"])
        left = word["left"]
        if columns is None:
            col = _place(horizontal, left, word["width"])
        else:
            col = bisect_right(columns, left)
            if not 0 < col < len(columns) or left + word["width"] > columns[col]:
                col = None
        if row is None or col is None:
            unplaced.append({"word": i, "row": row, "column": col})
        else:
            groups[row, col].append(i)

    cells = []
    for (row, col), ids in sorted(groups.items()):
        ids.sort(key=lambda i: words[i - 1]["left"])
        boxes = [words[i - 1] for i in ids]
        flags = {flag for box in boxes for flag in box.get("flags", [])}
        if any(box["confidence"] < 80 for box in boxes):
            flags.add("low_confidence")
        if any(a["left"] + a["width"] > b["left"] for a, b in pairwise(boxes)):
            flags.add("overlapping_words")
        cells.append(
            {
                "row": row,
                "column": col,
                "text": " ".join(box["text"] for box in boxes),
                "words": ids,
                "flags": sorted(flags),
            }
        )
    return {"reading": reading, "columns": columns, "cells": cells, "unplaced": unplaced}


def _cells(data: dict) -> tuple[dict, dict, dict | None]:
    if data.keys() == {"cells"}:
        if not isinstance(data["cells"], list) or not data["cells"]:
            raise LibraryError("Supply a nonempty array of cells")
        review = {}
        citation = None
        for cell in data["cells"]:
            if not isinstance(cell, dict) or cell.keys() != {"row", "column", "text"}:
                raise LibraryError("Expected row, column and text")
            if not _integer(cell["row"]) or not _integer(cell["column"]):
                raise LibraryError("Expected positive row and column")
            if not isinstance(cell["text"], str) or not cell["text"].strip():
                raise LibraryError("Expected nonblank cell text")
    elif data.keys() == {"reading", "columns", "cells", "unplaced"}:
        # Rebuild the derived layout to catch inconsistent or edited projections.
        expected = table(data["reading"], columns=data["columns"])
        try:
            matches = json.dumps(expected, sort_keys=True) == json.dumps(data, sort_keys=True)
        except (TypeError, ValueError, RecursionError):
            matches = False
        if not matches:
            raise LibraryError("Table disagrees with the reading or column edges")
        citation = data["reading"].get("citation")
        review = {
            "flags": data["reading"].get("flags", []),
            "cells": [cell for cell in data["cells"] if cell["flags"]],
            "unplaced": data["unplaced"],
        }
    else:
        raise LibraryError("Expected a table or hand-entered cells")
    cells = {(c["row"], c["column"]): c["text"] for c in data["cells"]}
    if len(cells) != len(data["cells"]):
        raise LibraryError("Duplicate cell position")
    return cells, review, citation


def _tokens(data: dict) -> tuple[list, dict, dict | None]:
    if data.keys() == _OCR:
        _words(data)
    elif data.keys() != {"text"} or not isinstance(data["text"], str):
        raise LibraryError("Expected text or one complete OCR reading")
    tokens = []
    line = column = 1
    breaks = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
    for match in re.finditer(rf"\S+|[^\S{breaks}]+|\r\n|[{breaks}]", data["text"]):
        text = match.group()
        tokens.append({"line": line, "column": column, "text": text})
        if text[0] in breaks:
            line += 1
            column = 1
        else:
            column += len(text)
    flags = data.get("flags", [] if data["text"].strip() else ["no_text"])
    return tokens, {"flags": flags}, data.get("citation")


def _difference(first: dict | None, second: dict | None) -> dict:
    numeric = any(ch.isnumeric() for item in (first, second) if item for ch in item["text"])
    return {"kind": "numeric" if numeric else "token", "first": first, "second": second}


def _positions(cells: dict) -> dict:
    positions = defaultdict(list)
    for (row, col), text in sorted(cells.items()):
        positions[text].append({"row": row, "column": col, "text": text})
    return positions


def compare_readings(first: object, second: object) -> dict:
    """Locate exact disagreements and possible relocations. Neither side is a key."""
    if not isinstance(first, dict) or not isinstance(second, dict):
        raise LibraryError("Expected two readings or two tables")
    differences = []
    moves = []
    if "cells" in first or "cells" in second:
        a, left, ref_a = _cells(first)
        b, right, ref_b = _cells(second)
        for pos in sorted(a.keys() | b.keys()):
            if a.get(pos) != b.get(pos):
                loc = {"row": pos[0], "column": pos[1]}
                differences.append(
                    _difference(
                        loc | {"text": a[pos]} if pos in a else None,
                        loc | {"text": b[pos]} if pos in b else None,
                    )
                )
        before, after = _positions(a), _positions(b)
        for text, places in before.items():
            if len(places) == len(after.get(text, [])) == 1 and places != after[text]:
                moves.append({"first": places[0], "second": after[text][0]})
    else:
        a, left, ref_a = _tokens(first)
        b, right, ref_b = _tokens(second)
        matcher = SequenceMatcher(str.isspace, [t["text"] for t in a], [t["text"] for t in b])
        for op, i, j, k, m in matcher.get_opcodes():
            if op != "equal":
                for x, y in zip_longest(a[i:j], b[k:m]):
                    if not x or not y or x["text"] != y["text"]:
                        differences.append(_difference(x, y))
    if ref_a and ref_b and ref_a != ref_b:
        raise LibraryError("Readings refer to different sources or locations")
    return {
        "differences": differences,
        "possible_moves": moves,
        "review": {"first": left, "second": right},
        "citations": {"first": ref_a, "second": ref_b},
    }


def _upper(population: int, size: int, found: int) -> int:
    """Largest population count with hypergeometric lower tail at least 1/40."""
    if found == size or size == population:
        return population - size + found
    total = math.comb(population, size)
    low, high = found, population - size + found
    while low < high:
        count = (low + high + 1) // 2
        # Start at found and sum down, stopping once this count is plausible.
        term = math.comb(count, found) * math.comb(population - count, size - found)
        tail = term
        j = found
        while tail * 40 < total and j > max(0, size + count - population):
            term = term * j * (population - count - size + j) // ((count - j + 1) * (size - j + 1))
            tail += term
            j -= 1
        if tail * 40 < total:
            high = count - 1
        else:
            low = count
    return low


def quality(
    population: object, *, size: int, seed: str, observations: object = _NO_OBSERVATIONS
) -> dict:
    """Draw a stable sample, optionally reporting exact conservative 95% error bounds."""
    label(seed)
    if not isinstance(population, list) or not _integer(size) or size > len(population):
        raise LibraryError("Sample size must be a positive integer within the population")
    if len({label(key) for key in population}) != len(population):
        raise LibraryError("Expected unique population IDs")

    def rank(key: str) -> tuple[bytes, str]:
        pair = json.dumps([seed, key], separators=(",", ":")).encode("ascii")
        return sha256(pair).digest(), key

    sample = sorted(population, key=rank)[:size]
    n = len(population)
    result = {"population": n, "size": size, "seed": seed, "sample": sample}
    if observations is _NO_OBSERVATIONS:
        return result
    if not isinstance(observations, list):
        raise LibraryError("Expected an array of observations")
    remaining = set(sample)
    counts = {"ok": 0, "error": 0, "unresolved": 0}
    for record in observations:
        if not isinstance(record, dict) or record.keys() != {"id", "outcome"}:
            raise LibraryError("Expected an observation ID and outcome")
        key = label(record["id"])
        outcome = label(record["outcome"])
        if key not in remaining or outcome not in counts:
            raise LibraryError("Unknown or duplicate sample ID or invalid outcome")
        counts[outcome] += 1
        remaining.remove(key)
    # Lower end assumes all unknowns are good. Upper end assumes all are errors.
    lower = n - _upper(n, size, size - counts["error"])
    upper = _upper(n, size, size - counts["ok"])
    return result | {
        "counts": counts | {"unobserved": len(remaining)},
        "population_errors_95": [lower, upper],
        "population_error_rate_95": [lower / n, upper / n],
    }


def _number(value: str) -> int:
    if value.isascii() and value.isdecimal():
        try:
            return int(value)
        except ValueError:
            pass
    raise LibraryError("Expected a nonnegative integer")


def _once(values):
    if len(values) != 1:
        raise LibraryError("Specify each option only once")
    return values[0]


def _run_table(args):
    columns = [_number(e) for e in _once(args.columns)] if args.columns else None
    return table(read_json(args.words), columns=columns)


def _run_quality(args):
    observations = read_json(_once(args.observations)) if args.observations else _NO_OBSERVATIONS
    return quality(
        read_json(args.population),
        size=_number(_once(args.size)),
        seed=_once(args.seed),
        observations=observations,
    )


def register(commands) -> None:
    summary = "Group OCR word boxes into cells for inspection"
    sub = commands.add_parser("table", help=summary, description=summary, allow_abbrev=False)
    sub.add_argument("words", type=Path)
    sub.add_argument(
        "--columns",
        nargs="+",
        action="append",
        metavar="X",
        help="Pixel edges including both outer edges",
    )
    sub.set_defaults(handler=_run_table)

    summary = "Locate numeric, token and cell disagreements in two readings"
    sub = commands.add_parser(
        "compare-readings", help=summary, description=summary, allow_abbrev=False
    )
    sub.add_argument("first", type=Path)
    sub.add_argument("second", type=Path)
    sub.set_defaults(
        handler=lambda args: compare_readings(read_json(args.first), read_json(args.second))
    )

    summary = "Draw a stable sample and bound population errors after review"
    sub = commands.add_parser("quality", help=summary, description=summary, allow_abbrev=False)
    sub.add_argument("population", type=Path)
    sub.add_argument("--size", required=True, action="append")
    sub.add_argument("--seed", required=True, action="append")
    sub.add_argument("--observations", type=Path, action="append")
    sub.set_defaults(handler=_run_quality)
