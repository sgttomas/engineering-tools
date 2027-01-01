"""Check extractive answers against local evidence before producing examples."""

from __future__ import annotations

from pathlib import Path

from .inventory import label
from .library import Evidence
from .model import PARTITIONS, LibraryError, Source
from .partition import plan
from .scoring import score


def assignments(sources: tuple[Source, ...], seed: str) -> dict[str, str]:
    # Metadata-only adapters may omit digests. Local datasets should never miss
    # byte-identical copies simply because the operator forgot to pin a file.
    if any(s.path and not s.sha256 and not s.uses.isdisjoint(PARTITIONS) for s in sources):
        raise LibraryError("Pin every local dataset source before planning a split")
    return plan(sources, seed=seed)


def _checked(
    root: Path, sources: tuple[Source, ...], rows: object, purpose: str, seed: str
) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise LibraryError("Expected a nonempty list of question records")
    allocation = assignments(sources, seed)
    evidence = Evidence(root, (s for s in sources if allocation.get(s.id) == purpose))
    seen = set()
    result = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or row.keys() != {"id", "question", "answer", "citation"}:
            raise LibraryError(f"Question {number} has unexpected or missing fields")
        task_id = label(row["id"])
        if task_id in seen:
            raise LibraryError("Duplicate question ID")
        seen.add(task_id)
        question = label(row["question"])
        try:
            evidence.check(row["citation"], row["answer"])
        except LibraryError as exc:
            raise LibraryError(f"Question {number}: {exc}") from exc
        result.append(
            {
                "id": task_id,
                "question": question,
                "answer": row["answer"],
                "citations": [row["citation"]],
            }
        )
    return result


def examples(
    root: Path,
    sources: tuple[Source, ...],
    rows: object,
    *,
    purpose: str = "training",
    seed: str = "0",
) -> list[dict]:
    """Export a single permitted partition. Evaluation keys stay with the scorer."""
    if purpose not in ("training", "development"):
        raise LibraryError("Examples require training or development permission")
    return _checked(root, sources, rows, purpose, seed)


def evaluate(
    root: Path, sources: tuple[Source, ...], rows: object, submissions: object, *, seed: str = "0"
) -> dict:
    checked = _checked(root, sources, rows, "evaluation", seed)
    expected = [{k: v for k, v in row.items() if k != "question"} for row in checked]
    return score(expected, submissions)
