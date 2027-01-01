"""Invent a small study or prepare training questions and reviewed page images."""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
import warnings
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from . import dataset, inventory, library
from .model import LibraryError, Passage, Source
from .output import fresh_directory, write_json

_IMAGES = {".png": "PNG", ".jpeg": "JPEG", ".jpg": "JPEG"}


def synthetic(output: Path, *, seed: str = "0", count: int = 4) -> dict:
    """Make a pinned, invented retrieval study with separate candidate inputs."""
    inventory.label(seed)
    if type(count) is not int or count < 1:
        raise LibraryError("Choose a positive number of synthetic cases")
    with fresh_directory(output) as out:
        try:
            for name in ("sources", "candidate", "private"):
                (out / name).mkdir()
            sources, keys = _invent(out, seed, count)
        except OSError:
            raise LibraryError("Cannot write synthetic sources") from None
        dataset.evaluate(out, sources, keys, [], seed=seed)
        write_json(out / "inventory.json", inventory.to_inventory(sources))
        write_json(out / "private/evaluation.json", keys)
        prompts = [{"id": row["id"], "question": row["question"]} for row in keys]
        write_json(out / "candidate/questions.json", prompts)
    return {"sources": len(sources), "evaluation_questions": len(keys)}


def _invent(out: Path, seed: str, count: int) -> tuple[tuple[Source, ...], list[dict]]:
    sources = []
    keys = []
    # Increasing count adds panels without moving earlier ones between partitions.
    for i in range(1, 2 * count + 1):
        purpose = "training" if i % 2 else "evaluation"
        code = sha256(f"{seed}/{purpose}/{i}".encode()).hexdigest().upper()
        panel = f"Juniper-{i:04d}-{code[:6]}"
        tag, color = f"Flint-{code[6:12]}", f"Azure-{code[12:18]}"
        lines = [
            f"The label for the {panel} panel is {tag}.",
            f"The color for the {panel} panel is {color}.",
        ]
        files = {"txt": "\n".join(lines) + "\n"}
        if purpose == "training":
            files["csv"] = f"Panel,Label,Color\n{panel},{tag},{color}\n"
        for suffix, content in files.items():
            name = f"card-{i:04d}-{code[18:30]}.{suffix}"
            data = content.encode("utf-8")
            (out / "sources" / name).write_bytes(data)
            source = Source(
                id=name,
                family=panel,
                revision="A",
                title=f"Fictional panel {panel}",
                uses=frozenset({"search", purpose}),
                path=f"sources/{name}",
                sha256=sha256(data).hexdigest(),
            )
            sources.append(source)
            if purpose == "evaluation":
                for n, term in enumerate(("tag", "hue"), 1):
                    question = f"What {term} does the {panel} panel use? Quote the entire line."
                    keys.append(
                        {
                            "id": f"eval-{i // 2}-{n}",
                            "question": question,
                            "answer": lines[n - 1],
                            "citation": library.citation(source, f"line:{n}"),
                        }
                    )
    return tuple(sources), keys


def _quote(text: str) -> str:
    # Sheet names and cell values can include embedded newlines or other controls.
    return json.dumps(text, ensure_ascii=not text.isprintable())


def _prompt(source: Source, item: Passage, values: dict[str, str]) -> str:
    ref = f"{_quote(source.id)} (revision {_quote(source.revision)})"
    place = _quote(item.location)
    cell = re.fullmatch(r"(cell:|'.*'!)([A-Z]+)([0-9]+)", item.location, re.DOTALL)
    if cell:
        prefix, column, row = cell.groups()
        header = values.get(f"{prefix}{column}1")
        key = values.get(f"{prefix}A{row}")
        if row != "1" and column != "A" and header and key and item.text not in (header, key):
            return (
                f"In {ref}, what is the {_quote(header)} value for {_quote(key)} "
                f"at {place}? Copy the whole cell."
            )
        return f"In {ref}, what is the exact value of cell {place}?"
    subject = re.match(r"([^:=\r\n]{1,80}?)(?: is | are |[:=])\s*\S", item.text)
    if subject and subject[1].strip():
        return (
            f"In {ref}, what does the passage at {place} say about "
            f"{_quote(subject[1].strip())}? Quote the entire passage."
        )
    return f"In {ref}, what is the exact text at {place}? Copy the entire passage."


def questions(path: Path, *, seed: str = "0") -> list[dict]:
    """Create one located question per training passage, checked for exact replay."""
    sources = library.load(path)
    split = dataset.assignments(sources, inventory.label(seed))
    rows = []
    for source in sorted(sources, key=lambda s: s.id):
        if split.get(source.id) != "training" or not source.path:
            continue
        if Path(source.path).suffix.lower() in _IMAGES:
            continue
        passages = library._passages(path.parent, source)
        values = {item.location: item.text for item in passages}
        for item in passages:
            citation = library.citation(source, item.location)
            identity = json.dumps(citation, sort_keys=True).encode()
            rows.append(
                {
                    "id": "q-" + sha256(identity).hexdigest(),
                    "question": _prompt(source, item, values),
                    "answer": item.text,
                    "citation": citation,
                }
            )
    if not rows:
        raise LibraryError("No training passages available")
    dataset.examples(path.parent, sources, rows, seed=seed)
    return rows


def _identity(value: object) -> str:
    return unicodedata.normalize("NFKC", inventory.label(value)).casefold()


def _reviewed(rows: object, permitted: dict[str, Source]) -> list[tuple[Source, dict]]:
    if not isinstance(rows, list) or not rows:
        raise LibraryError("Expected a nonempty list of reviewed transcripts")
    seen_ids, seen_images = set(), set()
    accepted = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {
            "id",
            "citation",
            "transcript",
            "transcriber",
            "review",
        }:
            raise LibraryError("Expected a complete transcript record")
        ref = row["citation"]
        if not isinstance(ref, dict):
            raise LibraryError("Expected an image citation")
        source = permitted.get(inventory.label(ref.get("source")))
        if (
            not source
            or not source.path
            or Path(source.path).suffix.lower() not in _IMAGES
            or ref != library.citation(source, "page:1")
        ):
            raise LibraryError("Expected an exact citation for a training image")
        task = inventory.label(row["id"])
        if task in seen_ids or source.sha256 in seen_images:
            raise LibraryError("Duplicate example ID or image")
        seen_ids.add(task)
        seen_images.add(source.sha256)
        text = row["transcript"]
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise LibraryError("Expected a nonblank transcript")
        try:
            digest = sha256(text.encode("utf-8")).hexdigest()
        except UnicodeError:
            raise LibraryError("Expected a UTF-8 transcript") from None
        review = row["review"]
        if (
            not isinstance(review, dict)
            or review.keys() != {"reviewer", "approved", "image_sha256", "transcript_sha256"}
            or review["image_sha256"] != source.sha256
            or review["approved"] is not True
            or _identity(review["reviewer"]) == _identity(row["transcriber"])
            or review["transcript_sha256"] != digest
        ):
            raise LibraryError("Expected independent approval of the exact transcript")
        accepted.append((source, row))
    return accepted


def _check_image(data: bytes, suffix: str) -> None:
    try:
        from PIL import Image
    except ImportError:
        raise LibraryError("Validating page images requires Pillow") from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with Image.open(BytesIO(data), formats=[_IMAGES[suffix]]) as image:
                image.verify()
            with Image.open(BytesIO(data), formats=[_IMAGES[suffix]]) as image:
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError
                image.load()
    except Exception:
        raise LibraryError("Expected a readable PNG or JPEG matching its extension") from None


def vision_examples(path: Path, reviews: Path, output: Path, *, seed: str = "0") -> dict:
    """Package original image bytes and human-approved transcripts for training."""
    sources = library.load(path)
    split = dataset.assignments(sources, inventory.label(seed))
    permitted = {s.id: s for s in sources if split.get(s.id) == "training"}
    inventory.separate_files(path.parent, sources, reviews)
    accepted = _reviewed(inventory.read_json(reviews), permitted)
    examples = []
    with fresh_directory(output) as out:
        try:
            (out / "images").mkdir()
            for n, (source, row) in enumerate(accepted, 1):
                data = inventory.read_pinned(path.parent, source)
                suffix = Path(source.path).suffix.lower()
                _check_image(data, suffix)
                name = f"images/{n:06d}{suffix}"
                (out / name).write_bytes(data)
                examples.append(
                    {
                        "id": row["id"],
                        "image": name,
                        "question": "Transcribe the page exactly, preserving line breaks.",
                        "answer": row["transcript"],
                        "citations": [row["citation"]],
                    }
                )
        except OSError:
            raise LibraryError("Cannot write page images") from None
        write_json(out / "examples.json", examples)
    return {"examples": len(examples)}


def _count(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected an integer count") from None


def register(commands) -> None:
    for name, help_text, handler in (
        ("synthetic", "Create an invented inventory with separate prompts and keys", _synthetic),
        ("questions", "Generate checked extractive questions for training", _questions),
        ("vision-examples", "Package training images with reviewed transcripts", _vision),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        if name != "synthetic":
            sub.add_argument("inventory", type=Path)
        if name == "vision-examples":
            sub.add_argument("reviews", type=Path)
        if name != "questions":
            sub.add_argument("output", type=Path, help="New local directory")
        if name == "synthetic":
            sub.add_argument("--count", type=_count, default=4, help="Panels per partition")
        sub.add_argument("--seed", default="0", help="Use the same seed across a study")
        sub.set_defaults(handler=handler)


def _synthetic(args):
    return synthetic(args.output, count=args.count, seed=args.seed)


def _questions(args):
    return questions(args.inventory, seed=args.seed)


def _vision(args):
    return vision_examples(args.inventory, args.reviews, args.output, seed=args.seed)
