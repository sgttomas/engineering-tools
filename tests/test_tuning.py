"""Small invented training cases and an optional random CPU model."""

import argparse
import json
import logging
import unittest
from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from englib import tuning
from englib.inventory import read_json
from englib.model import LibraryError

DEMO = Path(__file__).resolve().parents[1] / "examples"
INVENTORY = DEMO / "inventory.json"
TRAINING = DEMO / "training.json"


class TuningTests(unittest.TestCase):
    def test_default_is_a_private_plan_without_a_model(self):
        parser = argparse.ArgumentParser()
        tuning.register(parser.add_subparsers())
        args = parser.parse_args(["fine-tune", str(INVENTORY), str(TRAINING), "--epochs", "2"])
        with patch.object(tuning, "_backend", side_effect=AssertionError):
            result = args.handler(args)
            self.assertEqual(result, tuning.fine_tune(INVENTORY, TRAINING, epochs=2))
        self.assertFalse(result["fitted"])
        self.assertEqual(result["plan"]["examples"], 1)
        self.assertEqual(result["plan"]["steps"], 2)
        for private in ("Violet", "manual-2", "label", str(DEMO)):
            self.assertNotIn(private, json.dumps(result))

    def test_redact_backend_and_cli_errors_and_restore_process_settings(self):
        parser = argparse.ArgumentParser()
        tuning.register(parser.add_subparsers())
        args = parser.parse_args(["fine-tune", "index", "tasks", "--epochs", "Secret"])
        with self.assertRaises(LibraryError) as error:
            args.handler(args)
        self.assertNotIn("Secret", str(error.exception))

        threads = []
        fake_torch = SimpleNamespace(
            get_num_threads=lambda: 3,
            set_num_threads=threads.append,
            device=lambda device: nullcontext(),
            random=SimpleNamespace(fork_rng=lambda devices: nullcontext()),
        )
        level = logging.root.manager.disable
        with patch.dict("sys.modules", torch=fake_torch), self.assertRaises(LibraryError) as error:
            with tuning._backend():
                raise ValueError("Secret")
        self.assertNotIn("Secret", str(error.exception))
        self.assertEqual(threads, [1, 3])
        self.assertEqual(logging.root.manager.disable, level)

    def test_refuse_unsafe_or_ambiguous_settings(self):
        for kwargs in (
            {"fit": True},
            {"fit": 1, "model": DEMO, "output": DEMO},
            {"model": DEMO, "output": DEMO},
            {"epochs": True},
            {"epochs": 0},
            {"max_length": 2},
            {"learning_rate": True},
            {"learning_rate": float("nan")},
            {"learning_rate": float("inf")},
            {"learning_rate": 0},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(LibraryError):
                tuning.fine_tune(INVENTORY, TRAINING, **kwargs)

    def test_reject_other_partitions_before_source_or_model_access(self):
        with (
            TemporaryDirectory() as tmp,
            patch("englib.inventory._read_file", side_effect=AssertionError),
            patch.object(tuning, "_backend", side_effect=AssertionError),
        ):
            root = Path(tmp)
            data = read_json(INVENTORY)
            index = root / "inventory.json"
            output = root / "out"
            for use in ("evaluation", "development"):
                data["sources"][2]["uses"] = [use]
                index.write_text(json.dumps(data))
                with self.assertRaisesRegex(LibraryError, "outside"):
                    tuning.fine_tune(
                        index, DEMO / "evaluation.json", fit=True, model=root, output=output
                    )
                self.assertFalse(output.exists())

    def test_discrepant_answer_aborts_before_training(self):
        bad = read_json(TRAINING)
        bad[0]["answer"] = "Secret mismatch"
        with (
            TemporaryDirectory() as tmp,
            patch.object(tuning, "_backend", side_effect=AssertionError),
        ):
            root = Path(tmp)
            path = root / "questions.json"
            path.write_text(json.dumps(bad))
            with self.assertRaises(LibraryError) as error:
                tuning.fine_tune(INVENTORY, path, fit=True, model=root, output=root / "out")
            self.assertNotIn("Secret", str(error.exception))
            self.assertFalse((root / "out").exists())

    def test_mask_prompt_keep_first_answer_and_stop_token(self):
        row = {"question": "Which colour?", "answer": "Indigo"}

        def encode(text, *, add_special_tokens):
            self.assertFalse(add_special_tokens)
            return SimpleNamespace(
                ids={tuning.prompt(row["question"]): [1, 2], "Indigo": [3]}[text]
            )

        tokenizer = SimpleNamespace(encode=encode, decode=lambda *a, **kw: "Indigo")
        ids, labels = tuning._tokens(tokenizer, row, eos=4, limit=4)
        self.assertEqual(ids, [1, 2, 3, 4])
        self.assertEqual(labels, [-100, -100, 3, 4])
        with self.assertRaisesRegex(LibraryError, "limit"):
            tuning._tokens(tokenizer, row, eos=4, limit=3)
        with self.assertRaisesRegex(LibraryError, "end marker"):
            tuning._tokens(tokenizer, row, eos=3, limit=4)
        tokenizer.decode = lambda *a, **kw: "[UNK]"
        with self.assertRaisesRegex(LibraryError, "exact"):
            tuning._tokens(tokenizer, row, eos=4, limit=4)

    def test_no_pickle_symlink_or_custom_code_fallback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text('{"model_type":"gpt2","auto_map":{}}')
            (root / "tokenizer.json").write_text("{}")
            (root / "pytorch_model.bin").write_bytes(b"discard")
            weights = root / "model.safetensors"
            with self.assertRaisesRegex(LibraryError, "ordinary"):
                tuning._base(root)
            weights.symlink_to(root / "pytorch_model.bin")
            with self.assertRaisesRegex(LibraryError, "ordinary"):
                tuning._base(root)
            weights.unlink()
            weights.write_bytes(b"")
            with self.assertRaisesRegex(LibraryError, "built-in"):
                tuning._base(root)

    def test_preserve_existing_output_and_remove_incomplete_output(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(tuning, "_backend", side_effect=LibraryError("Failure")),
        ):
            root = Path(tmp)
            keep = root / "keep"
            keep.write_text("safe")
            with self.assertRaises(LibraryError):
                tuning.fine_tune(INVENTORY, TRAINING, fit=True, model=DEMO, output=root)
            self.assertEqual(keep.read_text(), "safe")
            with self.assertRaisesRegex(LibraryError, "Failure"):
                tuning.fine_tune(INVENTORY, TRAINING, fit=True, model=DEMO, output=root / "out")
            self.assertFalse((root / "out").exists())

    @unittest.skipUnless(
        all(find_spec(pkg) for pkg in ("torch", "transformers", "safetensors", "tokenizers")),
        "requires tuning extra",
    )
    def test_fit_and_reload_random_cpu_fixture(self):
        import torch
        from safetensors.torch import save_model
        from tokenizers import Tokenizer
        from tokenizers.models import WordLevel
        from tokenizers.pre_tokenizers import WhitespaceSplit
        from transformers import GPT2Config, GPT2LMHeadModel

        with TemporaryDirectory() as tmp, torch.random.fork_rng(devices=[]):
            torch.manual_seed(42)
            base = Path(tmp) / "base"
            base.mkdir()
            output = Path(tmp) / "update"
            words = "<eos> <unk> The panel label is Violet. Question Answer".split()
            vocab = {word: i for i, word in enumerate(words)}
            tok = Tokenizer(WordLevel(vocab, unk_token="<unk>"))
            tok.pre_tokenizer = WhitespaceSplit()
            token_path = base / "tokenizer.json"
            tok.save(str(token_path))
            cfg = GPT2Config(
                vocab_size=len(vocab),
                n_embd=8,
                n_head=1,
                n_layer=1,
                n_positions=32,
                bos_token_id=0,
                eos_token_id=0,
            )
            original = GPT2LMHeadModel(cfg).eval()
            cfg.to_json_file(base / "config.json")
            save_model(original, base / "model.safetensors")

            with (
                patch("socket.socket.connect", side_effect=AssertionError),
                patch("torch.load", side_effect=AssertionError),
            ):
                result = tuning.fine_tune(INVENTORY, TRAINING, fit=True, model=base, output=output)
                tuned, tokenizer = tuning.load_tuned(base, output)

            self.assertTrue(result["fitted"])
            self.assertEqual(result["result"]["trainable_parameters"], 16)
            self.assertNotIn("Violet", (output / "manifest.json").read_text())
            self.assertEqual(tokenizer.get_vocab(), vocab)
            self.assertFalse(any(p.requires_grad for p in tuned.parameters()))
            changed = {
                key
                for key, p in tuned.named_parameters()
                if not torch.equal(p, original.get_parameter(key))
            }
            self.assertEqual(changed, {"transformer.ln_f.weight", "transformer.ln_f.bias"})

            original_json = token_path.read_bytes()
            token_path.write_bytes(original_json + b" ")
            with self.assertRaisesRegex(LibraryError, "fingerprint"):
                tuning.load_tuned(base, output)
            token_path.write_bytes(original_json)
            (output / "final_norm.safetensors").write_bytes(b"changed")
            with self.assertRaisesRegex(LibraryError, "fingerprint"):
                tuning.load_tuned(base, output)
