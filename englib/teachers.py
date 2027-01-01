"""Coordinate local teachers and select evidence-backed training examples and pairs."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .dataset import assignments, examples
from .inventory import label, read_json, to_inventory
from .library import Evidence, load
from .model import LibraryError, Source, StaleSourceError
from .output import write_json
from .scoring import score


def _digest(data: object) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("ascii")).hexdigest()


def _prepare(root, sources, questions, teachers, seed):
    if not isinstance(teachers, (list, tuple)) or not teachers:
        raise LibraryError("Specify at least one teacher")
    names = [label(name) for name in teachers]
    if len(names) != len(set(names)):
        raise LibraryError("Teacher names must be unique")
    checked = examples(root, sources, questions, purpose="training", seed=label(seed))
    prompts = [{"id": row["id"], "question": row["question"]} for row in checked]
    # Bind attempts to the declared study without hashing any hidden answers.
    study = _digest([to_inventory(sources), seed, sorted(names), prompts])
    requests = [
        {**prompt, "teacher": name, "task_sha256": _digest([study, name, prompt])}
        for prompt in prompts
        for name in names
    ]
    return checked, requests


def tasks(
    root: Path,
    sources: tuple[Source, ...],
    questions: object,
    teachers: list[str] | tuple[str, ...],
    *,
    seed: str = "0",
) -> list[dict]:
    """Return one key-free request per teacher and checked training question."""
    return _prepare(root, sources, questions, teachers, seed)[1]


def _validate(request: dict, response: object, key: dict) -> str:
    if not isinstance(response, dict) or any(response.get(k) != v for k, v in request.items()):
        raise LibraryError("Response does not match the teacher task")
    fields = response.keys() - request.keys()
    if fields == {"failure"} and response["failure"] in ("failed", "invalid"):
        return response["failure"]
    if fields != {"answer", "citations"}:
        raise LibraryError("Expected an answer and citations or an explicit failure")
    reference = {k: key[k] for k in ("id", "answer", "citations")}
    prediction = {k: response[k] for k in reference}
    result = score([reference], [prediction])
    if result["abstained"]:
        return "abstained"
    return "accepted" if result["passed"] else "rejected"


def _grounded(response: dict, evidence: Evidence) -> bool:
    # Wrong but real training passages make useful contrasts. An unavailable
    # source, fabricated answer or out-of-partition citation cannot make a pair.
    if not response["citations"]:
        return False
    try:
        for citation in response["citations"]:
            evidence.check(citation, response["answer"])
    except StaleSourceError:
        raise
    except LibraryError:
        return False
    return True


def _report(root, sources, checked, requests, responses, seed):
    if not isinstance(responses, list) or len(responses) != len(requests):
        raise LibraryError("Expected exactly one response per teacher task")
    index = {}
    for row in responses:
        if not isinstance(row, dict):
            raise LibraryError("Expected a teacher response")
        slot = (label(row.get("id")), label(row.get("teacher")))
        if slot in index:
            raise LibraryError("Duplicate teacher response")
        index[slot] = row

    allocation = assignments(sources, seed)
    evidence = Evidence(root, (s for s in sources if allocation.get(s.id) == "training"))
    keys = {q["id"]: q for q in checked}
    counts = dict(accepted=0, rejected=0, unsupported=0, abstained=0, failed=0, invalid=0)
    outcomes = []
    candidates = {key: {"accepted": [], "rejected": []} for key in keys}
    for request in requests:
        key, name = request["id"], request["teacher"]
        row = index.get((key, name))
        status = _validate(request, row, keys[key])
        if status == "rejected" and not _grounded(row, evidence):
            status = "unsupported"
        counts[status] += 1
        outcomes.append({"id": key, "teacher": name, "status": status})
        if status in ("accepted", "rejected"):
            candidates[key][status].append({k: row[k] for k in ("teacher", "answer", "citations")})

    accepted = []
    pairs = []
    for key, group in candidates.items():
        if group["accepted"]:
            accepted.append(keys[key])
        for chosen in group["accepted"]:
            for rejected in group["rejected"]:
                pairs.append(
                    {
                        "id": key,
                        "question": keys[key]["question"],
                        "chosen": chosen,
                        "rejected": rejected,
                    }
                )
    return {"counts": counts, "outcomes": outcomes, "examples": accepted, "pairs": pairs}


def assemble(
    root: Path,
    sources: tuple[Source, ...],
    questions: object,
    teachers: list[str] | tuple[str, ...],
    responses: object,
    *,
    seed: str = "0",
) -> dict:
    """Recheck a complete offline batch and derive examples and preferences."""
    checked, requests = _prepare(root, sources, questions, teachers, seed)
    return _report(root, sources, checked, requests, responses, seed)


def coordinate(
    root: Path,
    sources: tuple[Source, ...],
    questions: object,
    models: Mapping[str, Callable[[dict], dict]],
    *,
    seed: str = "0",
) -> dict:
    """Call trusted local adapters sequentially. Never give an adapter the training key."""
    if not isinstance(models, Mapping) or not all(callable(model) for model in models.values()):
        raise LibraryError("Expected a mapping of teacher names to callables")
    adapters = dict(models)
    checked, requests = _prepare(root, sources, questions, list(adapters), seed)
    keys = {q["id"]: q for q in checked}
    responses = []
    for request in requests:
        try:
            row = deepcopy(adapters[request["teacher"]](request.copy()))
        except Exception:
            row = {**request, "failure": "failed"}
        else:
            try:
                _validate(request, row, keys[request["id"]])
            except LibraryError:
                row = {**request, "failure": "invalid"}
        responses.append(row)
    # Adapters can take a long time. Recheck the key and task bindings on return.
    return assemble(root, sources, questions, list(adapters), responses, seed=seed)


def register(commands):
    for name, description in (
        ("teachers", "Prepare local teacher tasks or check a complete batch of responses"),
        ("preferences", "Select training preferences from checked teacher responses"),
    ):
        sub = commands.add_parser(name, help=description, description=description)
        sub.add_argument("inventory", type=Path)
        sub.add_argument("questions", type=Path)
        if name == "teachers":
            sub.add_argument("--responses", type=Path, help="Check a batch instead of making tasks")
        else:
            sub.add_argument("responses", type=Path)
        sub.add_argument("--teacher", action="append", required=True, help="Repeat per teacher")
        sub.add_argument("--seed", default="0", help="Use the same seed across a study")
        sub.add_argument("--output", type=Path, help="Save JSON in a new file")
        sub.set_defaults(handler=run)


def run(args):
    inputs = (args.inventory.parent, load(args.inventory), read_json(args.questions), args.teacher)
    if args.responses is None:
        result = tasks(*inputs, seed=args.seed)
    else:
        report = assemble(*inputs, read_json(args.responses), seed=args.seed)
        field = "examples" if args.command == "teachers" else "pairs"
        result = {key: report[key] for key in ("counts", "outcomes", field)}
    if args.output is not None:
        write_json(args.output, result)
        return {"tasks": len(result)} if args.responses is None else report["counts"]
    return result
