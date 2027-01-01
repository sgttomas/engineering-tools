"""Build supervised next-action examples from permitted, verified demonstrations."""

from __future__ import annotations

from pathlib import Path

from .dataset import assignments
from .inventory import label, parse_json, read_pinned
from .library import _passages, citation, load
from .model import LibraryError, Source
from .operator import validate_task, validate_trace
from .output import write_json

_TYPES = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


def _fields(row: object, fields: set[str]) -> None:
    if not isinstance(row, dict) or row.keys() != fields:
        raise LibraryError("Unexpected or missing corpus field")


def _document(root: Path, source: Source, key: str) -> dict:
    data = parse_json(read_pinned(root, source))
    _fields(data, {"application", "version", key})
    label(data["application"])
    label(data["version"])
    if not isinstance(data[key], list) or not data[key]:
        raise LibraryError("Expected a nonempty corpus input array")
    return data


def _catalogue(source: Source, rows: list, passages: dict) -> dict[str, dict]:
    catalogue = {}
    for index, row in enumerate(rows):
        _fields(row, {"op", "parameters", "citation", "text"})
        op = label(row["op"])
        params = row["parameters"]
        if op in catalogue or not isinstance(params, dict) or "op" in params:
            raise LibraryError("Repeated operation or invalid parameter declaration")
        for name, kind in params.items():
            label(name)
            if label(kind) not in _TYPES:
                raise LibraryError("Unknown operation parameter type")

        # Match against the exact extraction already selected for the corpus.
        ref = row["citation"]
        _fields(ref, {"source", "revision", "sha256", "location"})
        if not isinstance(ref["location"], str):
            raise LibraryError("Expected a manual location")
        passage = passages.get((label(ref["source"]), ref["location"]))
        if passage != {"citation": ref, "text": row["text"]}:
            raise LibraryError("Operation evidence does not match a selected manual passage")
        catalogue[op] = row | {"declared_at": citation(source, f"/operations/{index}")}
    return catalogue


def _reject_keys(value: object) -> None:
    """Reserve answer-key fields, even inside otherwise free-form adapter objects."""
    if isinstance(value, dict):
        if "expected" in value or "answer_key" in value:
            raise LibraryError("Keep evaluation keys outside training material")
        for item in value.values():
            _reject_keys(item)
    elif isinstance(value, list):
        for item in value:
            _reject_keys(item)


def _examples(source: Source, rows: list, catalogue: dict) -> list[dict]:
    examples = []
    seen = set()
    for index, row in enumerate(rows):
        _fields(row, {"id", "verified", "task", "episode"})
        key = label(row["id"])
        if key in seen or row["verified"] is not True:
            raise LibraryError("Require distinct, explicitly verified demonstrations")
        seen.add(key)
        _reject_keys(validate_task(row["task"]))
        episode = validate_trace(row["episode"])
        _reject_keys(episode)
        for number, step in enumerate(episode["steps"]):
            action = step["action"]
            declaration = catalogue.get(action["op"])
            if declaration is None:
                raise LibraryError("Demonstration uses an undeclared operation")
            params = declaration["parameters"]
            if action.keys() != {"op", *params} or any(
                type(action[name]) not in _TYPES[kind] for name, kind in params.items()
            ):
                raise LibraryError("Action does not match the declared parameters")

            # Reset arguments may include private simulator state. Use observations only.
            context = {
                "initial": episode["initial"],
                "history": episode["steps"][:number],
            }
            examples.append(
                {
                    "id": f"{key}/{number + 1}",
                    "input": context,
                    "target": action,
                    "citations": [
                        citation(source, f"/examples/{index}/episode/steps/{number}"),
                        declaration["declared_at"],
                        declaration["citation"],
                    ],
                }
            )
    return examples


def build(
    inventory: Path, *, manuals: list[str], operations: str, interactions: str, seed: str = "0"
) -> dict:
    """Build a local training corpus. Every selection is an inventory source ID."""
    if not isinstance(manuals, list) or not manuals:
        raise LibraryError("Select at least one application manual")
    ids = [label(key) for key in (*manuals, operations, interactions)]
    if len(set(ids)) != len(ids):
        raise LibraryError("Select a distinct source for each input")
    sources = load(inventory)
    allocation = assignments(sources, label(seed))
    permitted = {s.id: s for s in sources if allocation.get(s.id) == "training"}
    if any(key not in permitted or not permitted[key].path for key in ids):
        raise LibraryError("Select local sources assigned to training")

    root = inventory.parent
    definitions = _document(root, permitted[operations], "operations")
    demos = _document(root, permitted[interactions], "examples")
    if any(definitions[key] != demos[key] for key in ("application", "version")):
        raise LibraryError("Operations and demonstrations must use the same application version")

    passages = {}
    for key in manuals:
        source = permitted[key]
        for passage in _passages(root, source):
            place = (key, passage.location)
            if place in passages:
                raise LibraryError("Ambiguous manual location")
            passages[place] = {"citation": citation(source, passage.location), "text": passage.text}

    catalogue = _catalogue(permitted[operations], definitions["operations"], passages)
    return {
        "version": 1,
        "application": definitions["application"],
        "application_version": definitions["version"],
        "purpose": "training",
        "seed": seed,
        "permissions": {key: sorted(permitted[key].uses) for key in ids},
        "passages": list(passages.values()),
        "operations": list(catalogue.values()),
        "examples": _examples(permitted[interactions], demos["examples"], catalogue),
    }


def run(args) -> dict:
    data = build(
        args.inventory,
        manuals=args.manual,
        operations=args.operations,
        interactions=args.interactions,
        seed=args.seed,
    )
    write_json(args.output, data)
    return {key: len(data[key]) for key in ("passages", "operations", "examples")}


def register(commands):
    summary = "Build training examples from pinned manuals, operations and verified interactions"
    sub = commands.add_parser("corpus", help=summary, description=summary)
    sub.add_argument("inventory", type=Path)
    sub.add_argument("output", type=Path, help="New local JSON file")
    sub.add_argument("--manual", action="append", required=True, help="Manual ID, repeatable")
    sub.add_argument("--operations", required=True, help="Operation declarations source ID")
    sub.add_argument("--interactions", required=True, help="Verified demonstrations source ID")
    sub.add_argument("--seed", default="0", help="Use the same seed across a study")
    sub.set_defaults(handler=run)
