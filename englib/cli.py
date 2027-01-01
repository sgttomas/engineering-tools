"""Local command line. JSON on standard output, diagnostics on standard error."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

from .dataset import assignments, evaluate, examples
from .inventory import pin, read_json, separate_files, to_inventory
from .library import inspect, load, search, verify
from .model import LibraryError

TOOLS = (
    "demo",
    "cataloguing",
    "ocr",
    "quality",
    "table_review",
    "publication",
    "retrieval",
    "research_mcp",
    "evidence",
    "generation",
    "teachers",
    "audit",
    "tuning",
    "comparison",
    "outcomes",
    "calculation",
    "operator",
    "swbpipe",
    "corpus",
)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Argparse normally repeats malformed values, including paths or queries.
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: invalid arguments. See {self.prog} --help.\n")


def parser() -> argparse.ArgumentParser:
    app = _Parser(
        prog="englib",
        description="Work locally with a versioned reference inventory.",
        epilog="Results may contain private data. Keep them outside your software checkout.",
    )
    commands = app.add_subparsers(
        dest="command", title="commands", metavar="COMMAND", required=True
    )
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
    for name in TOOLS:
        importlib.import_module(f"englib.{name}").register(commands)
    return app


def run(args: argparse.Namespace) -> object:
    if hasattr(args, "inventory"):
        auxiliary = [
            value
            for name, value in vars(args).items()
            if name != "inventory" and isinstance(value, Path)
        ]
        if auxiliary:
            separate_files(args.inventory.parent, load(args.inventory), *auxiliary)
    if hasattr(args, "handler"):
        return args.handler(args)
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
        if result is not None:
            print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except LibraryError as exc:
        print(f"englib: {exc}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, ValueError, OverflowError, RecursionError):
        print(
            "englib: Cannot complete operation. Check local inputs and output paths.",
            file=sys.stderr,
        )
        return 2
    return 0
