"""Bind a claim and an optional human judgment to replayable source passages."""

from __future__ import annotations

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .inventory import label, read_json
from .library import Evidence, load
from .model import LibraryError, Source


def _binding(claim: str, hits: list[dict]) -> str:
    payload = json.dumps([claim, hits], sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode("ascii")).hexdigest()


def assess(root: Path, sources: tuple[Source, ...], claims: object) -> dict:
    """Return local review status. Only an explicitly supplied judgment can assert support."""
    if not isinstance(claims, list) or not claims:
        raise LibraryError("Expected at least one claim")
    evidence = Evidence(root, (s for s in sources if "search" in s.uses))
    rows = []
    for index, row in enumerate(claims, 1):
        if not isinstance(row, dict) or row.keys() - {"claim", "evidence", "review"}:
            raise LibraryError("Unexpected claim record")
        claim = row.get("claim")
        if not isinstance(claim, str) or not claim.strip() or "\x00" in claim:
            raise LibraryError("Expected a nonblank claim")
        hits = row.get("evidence")
        if not isinstance(hits, list) or not hits:
            raise LibraryError("A claim needs at least one cited passage")
        for hit in hits:
            if not isinstance(hit, dict) or hit.keys() != {"citation", "text"}:
                raise LibraryError("Expected citation and text")
            evidence.check(hit["citation"], hit["text"])
        binding = _binding(claim, hits)
        status = "unreviewed"
        if "review" in row:
            review = row["review"]
            if not isinstance(review, dict) or review.keys() != {
                "basis_sha256",
                "reviewer",
                "decision",
                "reason",
            }:
                raise LibraryError("Expected a complete review")
            if review["basis_sha256"] != binding:
                raise LibraryError("Claim or evidence changed since review")
            label(review["reviewer"])
            label(review["reason"])
            status = review["decision"]
            if status not in ("supported", "contradicted", "insufficient"):
                raise LibraryError("Unknown review decision")
        rows.append(
            {
                "row": index,
                "passages": len(hits),
                "exact_passage": any(claim == h["text"] for h in hits),
                "basis_sha256": binding,
                "review": status,
            }
        )
    return {"counts": dict(Counter(row["review"] for row in rows)), "claims": rows}


def register(commands):
    description = "Replay cited passages and check the scope of recorded human judgments"
    sub = commands.add_parser("claims", help=description, description=description)
    sub.add_argument("inventory", type=Path)
    sub.add_argument("claims", type=Path)
    sub.set_defaults(
        handler=lambda args: assess(
            args.inventory.parent, load(args.inventory), read_json(args.claims)
        )
    )
