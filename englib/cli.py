"""Local command line. JSON on standard output, diagnostics on standard error."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .dataset import assignments, evaluate, examples
from .inventory import pin, read_json, to_inventory
from .library import inspect, load, search, verify
from .model import LibraryError


def parser() -> argparse.ArgumentParser:
    app = argparse.ArgumentParser(
        prog="englib",
        description="Work locally with a versioned reference inventory.",
        epilog="Results may contain private data. Keep them outside your software checkout.",
    )
    commands = app.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("inspect", "Validate an inventory and count declared permissions without opening sources"),
        ("pin", "Print an inventory with verified fingerprints for permitted local files"),
        ("search", "Find a literal phrase with source citations"),
        ("verify", "Recheck saved search results against the same source versions"),
        ("split", "Assign related versions to one permitted dataset partition"),
        ("examples", "Check located answers and export training or development examples"),
        ("score", "Check evaluation answers and citations against a private answer key"),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.add_argument("inventory", type=Path)
        if name == "verify":
            sub.add_argument("results", type=Path)
        if name == "search":
            sub.add_argument("phrase")
        if name in ("split", "examples", "score"):
            sub.add_argument("--seed", default="0", help="Use the same seed across a study")
        if name in ("examples", "score"):
            sub.add_argument("questions", type=Path)
        if name == "examples":
            sub.add_argument("--purpose", choices=("training", "development"), default="training")
        if name == "score":
            sub.add_argument("submissions", type=Path)
    return app


def run(args: argparse.Namespace) -> object:
    sources = load(args.inventory)
    root = args.inventory.parent
    if args.command == "inspect":
        return inspect(sources)
    if args.command == "pin":
        return to_inventory(pin(root, sources))
    if args.command == "search":
        return search(root, sources, args.phrase)
    if args.command == "verify":
        return verify(root, sources, read_json(args.results))
    if args.command == "split":
        return assignments(sources, args.seed)
    questions = read_json(args.questions)
    if args.command == "examples":
        return examples(root, sources, questions, purpose=args.purpose, seed=args.seed)
    return evaluate(root, sources, questions, read_json(args.submissions), seed=args.seed)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        result = run(args)
    except LibraryError as exc:
        print(f"englib: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0
