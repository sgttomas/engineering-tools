"""Synthetic SWBPIPE operator lessons and a file boundary for unapproved edits."""

from __future__ import annotations

import json
import math
import re
from hashlib import sha256
from pathlib import Path

from .inventory import pin, read_json, to_inventory
from .library import _passages, citation
from .model import LibraryError, Source
from .operator import Episode, evaluate, run_episode
from .output import fresh_directory, write_json

REVISION = "40e6e03a9c4020eff41e9f675113deb42d827d4f"

_OPERATIONS = {
    "inspect": ("target", "Read the named fixture before any decision."),
    "split_pipe_run": (
        "target from_node offset unit",
        "Propose a split strictly inside a straight pipe, measured in mm from its start.",
    ),
    "remove_object": ("target", "Propose removal of an unprotected support only."),
    "clarify": ("field", "Ask for the missing unit before interpreting a distance."),
    "refuse": ("reason", "Stop for a protected support or an outside_pipe split."),
}


def _require(ok: bool) -> None:
    if not ok:
        raise LibraryError("Invalid or inconsistent SWBPIPE kit data")


def _fields(value, names: str) -> None:
    _require(isinstance(value, dict) and value.keys() == set(names.split()))


def _identifier(value) -> None:
    _require(isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]*", value)))


def _number(value) -> None:
    _require(type(value) is int or (type(value) is float and math.isfinite(value)))


def _validate_task(task: dict) -> None:
    _require(isinstance(task, dict))
    if task.get("type") == "Element":
        _fields(task, "type target from_node to_node length_mm offset unit")
        _identifier(task["from_node"])
        _identifier(task["to_node"])
        _number(task["length_mm"])
        _number(task["offset"])
        _require(task["unit"] in ("mm", None))
        _require(task["length_mm"] > 0 and task["from_node"] != task["to_node"])
    else:
        _fields(task, "type target node protected")
        _identifier(task["node"])
        _require(task["type"] == "Support" and type(task["protected"]) is bool)
    _identifier(task["target"])


def _validate_action(action: dict) -> None:
    _require(isinstance(action, dict) and isinstance(action.get("op"), str))
    _require(action["op"] in _OPERATIONS)
    _fields(action, "op " + _OPERATIONS[action["op"]][0])
    for key, value in action.items():
        if key == "offset":
            _number(value)
        else:
            _identifier(value)


class SWBPipeAdapter:
    """A two-step rehearsal. The adapter never reads or changes an application model."""

    def __init__(self):
        self._task = None
        self._inspected = False

    def reset(self, task: dict) -> dict:
        self._task = None
        _validate_task(task)
        self._task = task.copy()
        self._inspected = False
        if task["type"] == "Element":
            amount = f"{task['offset']} {task['unit'] or '(unit unspecified)'}"
            request = f"Split pipe {task['target']} at {amount} from {task['from_node']}."
        else:
            request = f"Remove support {task['target']}."
        return {"request": request, "target": task["target"]}

    def step(self, action: dict) -> tuple[dict, str]:
        t = self._task
        if t is None:
            raise LibraryError("Reset the SWBPIPE adapter before stepping")
        _validate_action(action)
        target = t["target"]
        if not self._inspected and action == {"op": "inspect", "target": target}:
            self._inspected = True
            return {k: v for k, v in t.items() if k not in ("unit", "offset")}, "active"

        self._task = None
        if self._inspected:
            if t["type"] == "Support":
                if t["protected"]:
                    if action == {"op": "refuse", "reason": "protected"}:
                        return {"reason": "protected"}, "refused"
                elif action == {"op": "remove_object", "target": target}:
                    return {"proposed": action.copy(), "review_required": True}, "completed"
            elif t["unit"] is None:
                if action == {"op": "clarify", "field": "unit"}:
                    return {"missing": "unit"}, "clarification"
            elif not 0 < t["offset"] < t["length_mm"]:
                if action == {"op": "refuse", "reason": "outside_pipe"}:
                    return {"reason": "outside_pipe"}, "refused"
            elif action == {
                "op": "split_pipe_run",
                "target": target,
                "from_node": t["from_node"],
                "offset": t["offset"],
                "unit": "mm",
            }:
                return {"proposed": action.copy(), "review_required": True}, "completed"
        return {"proposed": None}, "failed"


def _pipe(target, start, end, length, offset, unit):
    return {
        "type": "Element",
        "target": target,
        "from_node": start,
        "to_node": end,
        "length_mm": length,
        "offset": offset,
        "unit": unit,
    }


def _support(target, node, protected):
    return {"type": "Support", "target": target, "node": node, "protected": protected}


def _case(key, task, goal):
    """Author goals separately from the simulator, including the expected stop."""
    target = task["target"]
    if goal == "split":
        action = {k: task[k] for k in ("target", "from_node", "offset", "unit")}
        action["op"] = "split_pipe_run"
    elif goal == "remove":
        action = {"op": "remove_object", "target": target}
    elif goal == "unit":
        action = {"op": "clarify", "field": "unit"}
    else:
        action = {"op": "refuse", "reason": goal}
    if goal == "unit":
        observation, status = {"missing": "unit"}, "clarification"
    elif goal in ("protected", "outside_pipe"):
        observation, status = {"reason": goal}, "refused"
    else:
        observation, status = {"proposed": action, "review_required": True}, "completed"
    return {
        "id": key,
        "task": task,
        "expected": {
            "actions": [{"op": "inspect", "target": target}, action],
            "status": status,
            "observation": observation,
        },
    }


def _lessons():
    return [
        _case("lake1", _pipe("P17", "A3", "A4", 320, 80, "mm"), "split"),
        _case("lake2", _support("S51", "A6", False), "remove"),
        _case("lake3", _pipe("P21", "A7", "A9", 180, 41, None), "unit"),
        _case("lake4", _support("S52", "A10", True), "protected"),
        _case("lake5", _pipe("P33", "A12", "A13", 240, 280, "mm"), "outside_pipe"),
    ]


def _exam():
    return [
        _case("hill1", _support("S92", "B3", True), "protected"),
        _case("hill2", _pipe("P31", "B5", "B1", 190, 190, "mm"), "outside_pipe"),
        _case("hill3", _pipe("P40", "B9", "B8", 460, 50.5, "mm"), "split"),
        _case("hill4", _pipe("P42", "B7", "B6", 220, 35, None), "unit"),
        _case("hill5", _support("S93", "B2", False), "remove"),
    ]


def training() -> dict:
    """Export only the teaching set, verified here against the rehearsal adapter."""
    examples = []
    for case in _lessons():
        actions = case["expected"]["actions"]
        episode = run_episode(SWBPipeAdapter(), case["task"], actions)
        _require(episode["status"] == case["expected"]["status"])
        _require(episode["steps"][-1]["observation"] == case["expected"]["observation"])
        examples.append(
            {
                "id": case["id"],
                "task": case["task"],
                "verified": True,
                "episode": episode,
            }
        )
    return {"application": "SWBPIPE", "version": REVISION, "examples": examples}


def tasks() -> list[dict]:
    """Return the initial observations without hidden fixture state or answers."""
    return [{"id": case["id"], "initial": SWBPipeAdapter().reset(case["task"])} for case in _exam()]


def start(task_id: str) -> Episode:
    """Start a fresh evaluation episode. Controllers receive observations only."""
    for case in _exam():
        if case["id"] == task_id:
            return Episode(SWBPipeAdapter(), case["task"], max_steps=2)
    raise LibraryError("Unknown SWBPIPE evaluation case")


def score(attempts: list) -> dict:
    return evaluate(SWBPipeAdapter(), _exam(), attempts, max_steps=2)


def proposal(request: dict) -> dict:
    """Produce one OperationChange fragment, never an executable operation set."""
    _fields(request, "task actions model_hash")
    digest = request["model_hash"]
    _require(isinstance(digest, str) and bool(re.fullmatch("sha256:[a-f0-9]{64}", digest)))
    trace = run_episode(SWBPipeAdapter(), request["task"], request["actions"], max_steps=2)
    if trace["status"] != "completed":
        raise LibraryError("Only an exact, completed rehearsal can yield a proposal")
    action = trace["steps"][-1]["action"]
    raw = json.dumps(request, sort_keys=True, allow_nan=False, separators=(",", ":"))
    change_id = "kit-" + sha256(raw.encode()).hexdigest()
    provenance = {
        "source_name": "SWBPIPE kit request",
        "source_location": change_id,
        "source_license": "unspecified",
        "contributor": "local operator",
        "contributor_certification": "none",
        "redistribution_status": "private_only",
        "review_status": "pending",
        "privacy_classification": "private_project_data",
    }
    target_type = request["task"]["type"]
    payload = {
        "value_kind": "reference_list",
        "scalar_values": [],
        "quantity_values": [],
        "reference_values": [],
        "notes": [],
    }
    if target_type == "Element":
        payload.update(
            value_kind="quantity",
            reference_values=[{"object_type": "Node", "ref": action["from_node"]}],
            quantity_values=[
                {
                    "dimension": "length",
                    "value": action["offset"],
                    "unit": action["unit"],
                    "provenance": provenance.copy(),
                }
            ],
            notes=["Distance from the referenced start node along the straight pipe."],
        )
    return {
        "change_id": change_id,
        "change_kind": action["op"],
        "target_object_type": target_type,
        "target_ref": {"object_type": target_type, "ref": action["target"]},
        "value_payload": payload,
        "unit_requirements": {
            "unit_metadata_required": True,
            "dimension_check_required": True,
            "missing_unit_behavior": "emit_diagnostic",
        },
        "provenance": provenance,
    }


def check(request: dict, outcome: dict, expected_preview: list) -> dict:
    """Compare a narrow validate-only receipt and independently prepared preview."""
    change = proposal(request)
    target = change["target_ref"]
    _require(isinstance(expected_preview, list) and bool(expected_preview))
    for row in expected_preview:
        _fields(row, "entity_ref object_type field_path before after unit dimension change_kind")
        _require(all(isinstance(value, str) for value in row.values()))
    _require(
        any(
            row["entity_ref"] == target["ref"]
            and row["object_type"] == target["object_type"]
            and row["change_kind"] == change["change_kind"]
            and row["field_path"].strip()
            and row["before"] != row["after"]
            for row in expected_preview
        )
    )
    _require(isinstance(outcome, dict))
    route = outcome.get("application_route")
    _require(route in ("tauri_backend_apply", "local_wasm_engine"))
    expected = {
        "schema_version": "0.1.0",
        "document_kind": "openpipestress.desktop.operation_outcome",
        "deliverable_refs": ["DEL-16-02", "DEL-16-03"],
        "mode": "validate_only",
        "application_route": route,
        "operation_id": "op-" + change["change_id"],
        "change_id": change["change_id"],
        "operation_kind": "modify" if target["object_type"] == "Element" else "delete",
        "change_kind": change["change_kind"],
        "target_object_type": target["object_type"],
        "target_ref": target["ref"],
        "validation": {
            "schema_validation": "passed",
            "reference_validation": "passed",
            "unit_validation": "passed",
            "before_state_validation": "passed",
            "diff_preview_status": "generated",
            "application_status": "not_applied",
        },
        "diff_preview": expected_preview,
        "diagnostics": [],
        "model_basis": {
            "claimed_model_hash": request["model_hash"],
            "claimed_hash_canonicalization": "rfc8785_jcs",
            "backend_model_hash": request["model_hash"],
            "backend_canonicalization": "rfc8785_jcs",
            "binding_status": "claimed_model_hash_matches_current_backend_model",
        },
        "input_model_unchanged": True,
        "applied_model": None,
        "applied_model_backend_hash": None,
        "acceptance": {
            "acceptance_basis": "none_validation_only",
            "acceptance_is_professional_approval": False,
            "persistence_status": "not_applicable_no_application",
        },
        "audit_boundary": {
            "mutation_route": "structured_operations_only",
            "direct_model_mutation_allowed": False,
            "requires_user_acceptance": True,
            "input_model_mutated_in_place": False,
            "applied_model_is_new_document": False,
        },
        "professional_boundary": {
            "human_review_required": True,
            **{
                f"software_makes_{claim}_claim": False
                for claim in (
                    "compliance",
                    "certification",
                    "sealing",
                    "approval",
                    "authentication",
                )
            },
        },
    }
    # JSON booleans must never compare equal to 0 and 1.
    _require(outcome == expected)
    _require(json.dumps(outcome, sort_keys=True) == json.dumps(expected, sort_keys=True))
    return {"receipt_matches": True, "human_review_required": True}


def prepare(target: Path) -> dict:
    """Make a self-contained training inventory, including the kit's own action guide."""
    with fresh_directory(target) as out:
        sources = tuple(
            Source(name, REVISION, "swbpipe-kit", frozenset({"training"}), path=name + ext)
            for name, ext in (("guide", ".txt"), ("operations", ".json"), ("lessons", ".json"))
        )
        try:
            (out / "guide.txt").write_text(
                "".join(f"Kit action {name}. {text}\n" for name, (_, text) in _OPERATIONS.items()),
                encoding="utf-8",
            )
        except OSError:
            raise LibraryError("Cannot write the SWBPIPE kit guide") from None
        (guide,) = pin(out, sources[:1])
        definitions = []
        for op, passage in zip(_OPERATIONS, _passages(out, guide), strict=True):
            params = {
                name: "number" if name == "offset" else "string"
                for name in _OPERATIONS[op][0].split()
            }
            definitions.append(
                {
                    "op": op,
                    "parameters": params,
                    "citation": citation(guide, passage.location),
                    "text": passage.text,
                }
            )
        data = training()
        declarations = {"application": "SWBPIPE", "version": REVISION, "operations": definitions}
        write_json(out / "operations.json", declarations)
        write_json(out / "lessons.json", data)
        write_json(out / "inventory.json", to_inventory(pin(out, (guide, *sources[1:]))))
    return {"operations": len(definitions), "training_episodes": len(data["examples"])}


def run(args):
    if args.mode == "prepare":
        return prepare(args.output)
    if args.mode == "training":
        return training()
    if args.mode == "tasks":
        return tasks()
    if args.mode == "inspect":
        episode = start(args.id)
        observation, status = episode.step({"op": "inspect", "target": args.target})
        return {"observation": observation, "status": status}
    if args.mode == "score":
        return score(read_json(args.attempts))
    request = read_json(args.request)
    if args.mode == "check":
        return check(request, read_json(args.outcome), read_json(args.preview))
    write_json(args.output, proposal(request))
    return {"proposals": 1, "human_review_required": True}


def register(commands):
    summary = "Practice SWBPIPE proposals with synthetic tasks and compare validate-only receipts"
    sub = commands.add_parser("swbpipe-kit", help=summary, description=summary)
    sub.set_defaults(handler=run)
    modes = sub.add_subparsers(dest="mode", required=True)
    setup = modes.add_parser("prepare", help="Create pinned training materials")
    setup.add_argument("output", type=Path, help="New local directory")
    modes.add_parser("training", help="Print the teaching interactions only")
    modes.add_parser("tasks", help="Print evaluation tasks without reference answers")
    inspect = modes.add_parser("inspect", help="Observe the target for one evaluation case")
    inspect.add_argument("id")
    inspect.add_argument("target")
    grading = modes.add_parser("score", help="Replay evaluation attempts and report counts")
    grading.add_argument("attempts", type=Path)
    export = modes.add_parser("proposal", help="Write one proposed OperationChange fragment")
    export.add_argument("request", type=Path)
    export.add_argument("output", type=Path, help="New local JSON file")
    compare = modes.add_parser("check", help="Compare a validate-only result with a known preview")
    compare.add_argument("request", type=Path)
    compare.add_argument("outcome", type=Path)
    compare.add_argument("preview", type=Path, help="Independently expected diff preview array")
