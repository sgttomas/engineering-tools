"""Exact scoring of answers and their supporting evidence."""

import re

from .model import LibraryError

_Citation = tuple[str, str, str, str]


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _citations(values: list, where: str) -> set[_Citation]:
    citations = set()
    for value in values:
        if not isinstance(value, dict) or value.keys() != {
            "source",
            "revision",
            "location",
            "sha256",
        }:
            raise LibraryError(f"{where} has invalid citation fields")
        if not all(_text(field) for field in value.values()) or not re.fullmatch(
            r"[0-9a-f]{64}", value["sha256"]
        ):
            raise LibraryError(f"{where} has invalid citation text or SHA-256")
        citation = (value["source"], value["revision"], value["location"], value["sha256"])
        if citation in citations:
            raise LibraryError(f"{where} repeats a citation")
        citations.add(citation)
    return citations


def _records(rows: list[dict], *, reference: bool) -> dict[str, tuple[str | None, set[_Citation]]]:
    label = "expected" if reference else "submissions"
    if not isinstance(rows, list):
        raise LibraryError(f"{label} must be a list")
    if reference and not rows:
        raise LibraryError("Evaluation needs at least one expected item")

    records = {}
    for index, row in enumerate(rows):
        where = f"{label}[{index}]"
        if not isinstance(row, dict) or row.keys() != {"id", "answer", "citations"}:
            raise LibraryError(f"{where} requires exactly id, answer and citations")
        key, answer, values = row["id"], row["answer"], row["citations"]
        if not _text(key) or key in records:
            raise LibraryError(f"{where} has an invalid or duplicate ID")
        if not isinstance(values, list) or (reference and not values):
            raise LibraryError(f"{where} needs a valid citation list")
        if answer is None and not reference:
            if values:
                raise LibraryError(f"{where} cannot cite evidence when abstaining")
        elif not _text(answer):
            raise LibraryError(f"{where} needs a nonblank answer")
        records[key] = (answer, _citations(values, where))
    return records


def score(expected: list[dict], submissions: list[dict]) -> dict:
    """Count exact matches against a nonempty, independently verified reference.

    Missing IDs are omissions. A null answer with no citations is an abstention.
    Text comparisons preserve whitespace and case. Citation order is immaterial.
    """
    references = _records(expected, reference=True)
    responses = _records(submissions, reference=False)
    if responses.keys() - references.keys():
        raise LibraryError("Unknown submission ID")

    passed = abstained = answer_matches = citation_matches = 0
    for key, (answer, citations) in responses.items():
        if answer is None:
            abstained += 1
            continue
        target, evidence = references[key]
        answer_ok = answer == target
        citations_ok = citations == evidence
        answer_matches += answer_ok
        citation_matches += citations_ok
        passed += answer_ok and citations_ok
    return {
        "total": len(references),
        "passed": passed,
        "omitted": len(references) - len(responses),
        "abstained": abstained,
        "answer_matches": answer_matches,
        "citation_matches": citation_matches,
    }
