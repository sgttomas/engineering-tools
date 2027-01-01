"""Plan or explicitly fit a small final-layer update on checked training examples."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import dataset, library
from .inventory import label, read_json, separate_files, to_inventory
from .model import LibraryError
from .output import fresh_directory, write_json

# Only built-in decoder classes. No model discovery, Python plugins or Hub loader.
_DECODERS = {
    "gpt2": ("GPT2LMHeadModel", "transformer.ln_f"),
    "llama": ("LlamaForCausalLM", "model.norm"),
    "mistral": ("MistralForCausalLM", "model.norm"),
    "qwen2": ("Qwen2ForCausalLM", "model.norm"),
}
_BASE_FILES = ("config.json", "tokenizer.json", "model.safetensors")
_WEIGHTS = "final_norm.safetensors"
_FORMAT = "englib-final-norm-v1"


def _hash(data: object) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _file_hash(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise LibraryError("Expected an ordinary local file without symbolic links")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prompt(question: str) -> str:
    """The exact prefix used for each answer."""
    return f"Question\n{label(question)}\nAnswer\n"


def _tokens(tokenizer, row: dict, eos: int, limit: int) -> tuple[list[int], list[int]]:
    # Separate encoding keeps any boundary-spanning token out of the masked prefix.
    prefix = tokenizer.encode(prompt(row["question"]), add_special_tokens=False).ids
    answer = tokenizer.encode(row["answer"], add_special_tokens=False).ids
    if not prefix or not answer or eos in prefix or eos in answer:
        raise LibraryError("Expected nonempty prompt and answer tokens without an end marker")
    if tokenizer.decode(answer, skip_special_tokens=False) != row["answer"]:
        raise LibraryError("The tokenizer cannot preserve an exact answer")
    ids = prefix + answer + [eos]
    if len(ids) > limit:
        raise LibraryError("A complete training sequence exceeds the token limit")
    return ids, [-100] * len(prefix) + answer + [eos]


@contextmanager
def _backend():
    # Third-party diagnostics can quote paths or input content.
    previous_logging = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import torch

            previous = torch.get_num_threads()
            try:
                torch.set_num_threads(1)
                with torch.device("cpu"), torch.random.fork_rng(devices=[]):
                    yield torch
            finally:
                torch.set_num_threads(previous)
    except LibraryError:
        raise
    except ImportError:
        raise LibraryError("Install the tuning extra to use a local model") from None
    except Exception:
        raise LibraryError("Cannot process the local model or tuning output") from None
    finally:
        logging.disable(previous_logging)


def _base(directory: Path, expected: dict | None = None):
    if directory.is_symlink() or not directory.is_dir():
        raise LibraryError("Use an existing local model directory")
    hashes = {name: _file_hash(directory / name) for name in _BASE_FILES}
    if expected is not None and expected != hashes:
        raise LibraryError("Base model or tokenizer fingerprint mismatch")
    config = read_json(directory / "config.json")
    if (
        not isinstance(config, dict)
        or config.get("model_type") not in _DECODERS
        or config.keys() & {"auto_map", "quantization_config", "custom_pipelines"}
        or config.get("loss_type") not in (None, "ForCausalLM")
    ):
        raise LibraryError("Expected a supported built-in unquantized causal model")

    import transformers
    from safetensors.torch import load_model
    from tokenizers import Tokenizer

    # Construct directly and load a single strict state dict. Never fall back to pickle.
    name, layer = _DECODERS[config["model_type"]]
    decoder = getattr(transformers, name)
    settings = decoder.config_class.from_dict(config, attn_implementation="eager")
    model = decoder(settings).float().eval().requires_grad_(False)
    load_model(model, directory / "model.safetensors", strict=True, device="cpu")
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    return model, model.get_submodule(layer), tokenizer, hashes


def _fit(torch, model, norm, tokenizer, rows: list[dict], plan: dict) -> dict:
    eos = model.config.eos_token_id
    if type(eos) is not int or not 0 <= eos < model.config.vocab_size:
        raise LibraryError("Expected a single end-of-sequence token ID in the model")
    limit = min(plan["max_length"], model.config.max_position_embeddings)
    batches = [_tokens(tokenizer, row, eos, limit) for row in rows]
    # A lossy vocabulary can collapse revision labels, units or identifiers.
    # Refuse an update that would teach conflicting answers to the same tokens.
    targets = {}
    for ids, labels in batches:
        boundary = next(i for i, token in enumerate(labels) if token != -100)
        key = tuple(ids[:boundary])
        target = tuple(labels[boundary:])
        if targets.setdefault(key, target) != target:
            raise LibraryError("Identical tokenized prompts have conflicting targets")
    norm.requires_grad_(True)
    before = [p.detach().clone() for p in norm.parameters()]
    total_loss = 0.0
    for _ in range(plan["epochs"]):
        for ids, labels in batches:
            norm.zero_grad(set_to_none=True)
            # The causal model shifts labels by one token internally.
            loss = model(
                input_ids=torch.tensor([ids]), labels=torch.tensor([labels]), use_cache=False
            ).loss
            if not torch.isfinite(loss):
                raise LibraryError("Nonfinite training loss")
            total_loss += loss.item()
            loss.backward()
            with torch.no_grad():
                for p in norm.parameters():
                    p.add_(p.grad, alpha=-plan["learning_rate"])
                    if not torch.isfinite(p).all():
                        raise LibraryError("Nonfinite training update")
    if all(torch.equal(p, old) for p, old in zip(norm.parameters(), before, strict=True)):
        raise LibraryError("The requested fit made no parameter change")
    return {
        "trainable_parameters": sum(p.numel() for p in norm.parameters()),
        "mean_step_loss": total_loss / plan["steps"],
        "token_limit": limit,
    }


@dataclass(frozen=True)
class OperatorInputs:
    """Training source IDs to verify again before tuning a next-action predictor."""

    manuals: tuple[str, ...]
    operations: str
    interactions: str


def _operator_rows(inventory, selection, seed):
    from .corpus import build

    data = build(
        inventory,
        manuals=list(selection.manuals),
        operations=selection.operations,
        interactions=selection.interactions,
        seed=seed,
    )

    # Encode actions as data, never commands to run. The input contains only
    # observations available before this action, never the environment reset state.
    def encode(record):
        return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)

    return [
        {
            "id": row["id"],
            "question": encode(
                {
                    "application": data["application"],
                    "version": data["application_version"],
                    **row["input"],
                }
            ),
            "answer": encode(row["target"]),
            "citations": row["citations"],
        }
        for row in data["examples"]
    ]


def fine_tune(
    inventory: Path,
    questions: Path | OperatorInputs,
    *,
    seed: str = "0",
    epochs: int = 1,
    learning_rate: float = 0.001,
    max_length: int = 512,
    fit: bool = False,
    model: Path | None = None,
    output: Path | None = None,
) -> dict:
    """Verify training examples and plan by default. Only fit=True loads a model."""
    if type(epochs) is not int or epochs < 1 or type(max_length) is not int or max_length < 3:
        raise LibraryError("Use positive integer epochs and a token limit of at least three")
    if type(learning_rate) not in (int, float) or not 0 < learning_rate <= 1:
        raise LibraryError("Use a learning rate above zero and at most one")
    if type(fit) is not bool or fit != (model is not None) or fit != (output is not None):
        raise LibraryError("Supply --fit, --model and --output together to train")
    sources = library.load(inventory)
    controls = [] if isinstance(questions, OperatorInputs) else [questions]
    if model is not None:
        controls.extend(model / name for name in _BASE_FILES)
    separate_files(inventory.parent, sources, *controls)
    if isinstance(questions, OperatorInputs):
        rows = _operator_rows(inventory, questions, label(seed))
        if sources != library.load(inventory):
            raise LibraryError("Inventory changed while preparing the operator corpus")
    else:
        rows = dataset.examples(
            inventory.parent, sources, read_json(questions), purpose="training", seed=label(seed)
        )
    plan = {
        "target": "next_action" if isinstance(questions, OperatorInputs) else "exact_passage",
        "method": "final_norm_sgd",
        "inventory_sha256": _hash(to_inventory(sources)),
        "training_sha256": _hash(rows),
        "seed_sha256": _hash(seed),
        "examples": len(rows),
        "epochs": epochs,
        "steps": len(rows) * epochs,
        "learning_rate": learning_rate,
        "max_length": max_length,
    }
    if not fit:
        return {"fitted": False, "plan": plan}

    if output.resolve().is_relative_to(model.resolve()):
        raise LibraryError("Choose an output directory outside the base model")
    with fresh_directory(output) as out, _backend() as torch:
        from safetensors.torch import save_file

        decoder, norm, tokenizer, hashes = _base(model)
        result = _fit(torch, decoder, norm, tokenizer, rows, plan)
        save_file(norm.state_dict(), out / _WEIGHTS)
        manifest = {
            "format": _FORMAT,
            "base_sha256": hashes,
            "weights_sha256": _file_hash(out / _WEIGHTS),
            "plan": plan,
            "result": result,
        }
        write_json(out / "manifest.json", manifest)
    return {"fitted": True, **manifest}


def load_tuned(model: Path, output: Path):
    """Reapply a saved update to its matching frozen CPU model and return model, tokenizer."""
    with _backend():
        from safetensors.torch import load_model

        path = output / "manifest.json"
        if output.is_symlink() or path.is_symlink():
            raise LibraryError("Expected a local update without symbolic links")
        data = read_json(path)
        if (
            not isinstance(data, dict)
            or data.keys() != {"format", "base_sha256", "weights_sha256", "plan", "result"}
            or data["format"] != _FORMAT
            or not isinstance(data["base_sha256"], dict)
            or data["weights_sha256"] != _file_hash(output / _WEIGHTS)
        ):
            raise LibraryError("Invalid update manifest or weights fingerprint")
        decoder, norm, tokenizer, _ = _base(model, data["base_sha256"])
        load_model(norm, output / _WEIGHTS, strict=True, device="cpu")
        return decoder, tokenizer


def _run(args: argparse.Namespace) -> dict:
    # argparse's default conversion error includes the supplied value.
    try:
        epochs = int(args.epochs)
        rate = float(args.learning_rate)
        limit = int(args.max_length)
    except (ValueError, OverflowError):
        raise LibraryError("Use numbers for epochs, learning rate and token limit") from None
    selection = (
        OperatorInputs(tuple(args.manual), args.operations, args.interactions)
        if hasattr(args, "manual")
        else args.questions
    )
    return fine_tune(
        args.inventory,
        selection,
        seed=args.seed,
        epochs=epochs,
        learning_rate=rate,
        max_length=limit,
        fit=args.fit,
        model=args.model,
        output=args.output,
    )


def register(commands):
    for name, description in (
        (
            "fine-tune",
            "Plan or explicitly fit a small local causal model update on verified training rows",
        ),
        ("tune-operator", "Prepare a local next-action model update from checked demonstrations"),
    ):
        sub = commands.add_parser(
            name, help=description, description=description, allow_abbrev=False
        )
        sub.add_argument("inventory", type=Path)
        if name == "fine-tune":
            sub.add_argument(
                "questions", type=Path, help="Raw training questions with single citations"
            )
        else:
            sub.add_argument("--manual", action="append", required=True)
            sub.add_argument("--operations", required=True)
            sub.add_argument("--interactions", required=True)
        sub.add_argument("--seed", default="0", help="Study split seed (default 0)")
        sub.add_argument("--epochs", default=1, help="Complete passes (default 1)")
        sub.add_argument("--learning-rate", default=0.001, help="SGD step size (default 0.001)")
        sub.add_argument("--max-length", default=512, help="Token limit per row (default 512)")
        sub.add_argument("--fit", action="store_true", help="Explicitly enable CPU training")
        sub.add_argument("--model", type=Path, help="Local model directory for --fit")
        sub.add_argument("--output", type=Path, help="New directory for the fitted update")
        sub.set_defaults(handler=_run)
