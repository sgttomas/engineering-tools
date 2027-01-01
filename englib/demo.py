"""Run an offline example with temporary, invented inputs only."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import audit, corpus, generation, retrieval, swbpipe, tuning
from .inventory import read_json
from .library import load
from .output import write_json


def demo() -> dict:
    """Exercise real module interfaces without user documents, models or a solver."""
    with TemporaryDirectory(prefix="englib-demo-") as folder:
        study = Path(folder) / "study"
        generated = generation.synthetic(study, count=2)
        inventory = study / "inventory.json"
        sources = load(inventory)
        questions = generation.questions(inventory)
        training = study / "private" / "training.json"
        write_json(training, questions)
        keys = read_json(study / "private" / "evaluation.json")
        overlap = audit.audit(study, sources, {"training": questions, "evaluation": keys})
        retrieval_result = retrieval.benchmark(study, sources, keys, k=1)
        plan = tuning.fine_tune(inventory, training)
        kit = Path(folder) / "operator"
        lessons = swbpipe.prepare(kit)
        records = corpus.build(
            kit / "inventory.json",
            manuals=["guide"],
            operations="operations",
            interactions="lessons",
        )
        return {
            "synthetic": generated,
            "overlap_review_required": overlap["requires_review"],
            "retrieval": retrieval_result,
            "training_examples": plan["plan"]["examples"],
            "model_fitted": plan["fitted"],
            "operator": {
                **lessons,
                "training_steps": len(records["examples"]),
                "evaluation_tasks": len(swbpipe.tasks()),
            },
        }


def register(commands):
    summary = "Try retrieval, training preparation and a simulated operator with invented inputs"
    sub = commands.add_parser("demo", help=summary, description=summary)
    sub.set_defaults(handler=lambda args: demo())
