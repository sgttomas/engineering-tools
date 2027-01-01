# Fine-tune on checked training examples

Use `fine-tune` to test whether adjusting the final normalization layer of a
small local causal language model helps it produce short extractive answers.

## Check the plan

Run this example from the checkout with Python 3.11 or newer.

```sh
python3 -m englib fine-tune examples/inventory.json examples/training.json --epochs 2
```

It checks one invented example and reports two planned steps. The default
command loads no model and writes nothing. It checks evidence, permissions
and settings. Tokenization and model compatibility are checked at fit time.

Use the same pinned inventory and `--seed` as the [dataset split](datasets.md).
Supply raw training question records with `id`, `question`, `answer` and one
`citation` each. The command reruns `dataset.examples` in training mode before
opening any model files. The whole batch must pass. Keep development and
evaluation data, including answer keys, separate. Review questions for copied
answers or held-out content yourself. Source checks cannot detect these leaks.

## Fit a local update

The optional `tuning` extra requires PyTorch, Transformers, Tokenizers and
Safetensors. Install it from locally available wheels in a virtual environment,
for example with `python3 -m pip install --no-index --find-links /path/to/wheels '.[tuning]'`.
Include build dependencies in that directory.

Provide a trusted local model directory containing these three ordinary files.

| File | Expected contents |
| --- | --- |
| `config.json` | A built-in `gpt2`, `llama`, `mistral` or `qwen2` configuration with one integer `eos_token_id` |
| `tokenizer.json` | The matching fast tokenizer with its complete vocabulary |
| `model.safetensors` | One unquantized checkpoint matching the decoder's state dictionary |

The loader constructs the built-in model directly. It has no Hub lookup,
custom Python code, pickle fallback, shard discovery or chat template.
Use a model small enough to fit in CPU memory at float32 precision. Keep
inputs unchanged during the run. Model files and tokenizers must come from
a source you trust. The loader is not a sandbox for hostile content.

Choose a new output directory outside the base model and checkout. The
parent directory must exist. For a prepared local study, run

```sh
python3 -m englib fine-tune /study/pinned.json /study/train-questions.json \
  --seed 0 --epochs 1 --learning-rate 0.001 --max-length 512 \
  --fit --model /models/base --output /study/update-01
```

All three of `--fit`, `--model` and `--output` must be present to train.
The settings above are the defaults. Each complete pass visits rows in input
order with one stochastic gradient descent step per row. Choose positive
integer epochs, a learning rate above zero and at most one, and a length of
at least three tokens. The model's own position limit also applies.

The prompt is `Question\n{question}\nAnswer\n`. The tokenizer encodes it and
the answer separately without automatic special tokens, padding or truncation.
The input ends with one end-of-sequence token. Prompt labels use the ignore
index `-100`. The causal model shifts the labels, so it learns the first answer
token from the last prompt position and learns when to stop. The command
refuses empty token sequences, embedded end markers, answers that fail an exact
encode/decode round trip, overlong rows and identical tokenized prompts
with different targets. This last check is limited to the current batch.
Inspect how your tokenizer represents units and identifiers. It trains on answer text only.
Citations serve as evidence checks and are absent from the language target.

Training uses one CPU thread with dropout disabled. Run the model operations
in a dedicated process. They temporarily suppress Python diagnostics and set
PyTorch's thread count for the process. Only the scale and, where
present, bias of the final normalization layer can change. Input embeddings,
all decoder blocks and the output projection remain frozen. This limited
adaptation may have little effect. The mean per-step training loss is a
diagnostic. Assess answer quality separately on permitted held-out questions.

## Reload the update

`final_norm.safetensors` holds the fitted normalization tensors.
`manifest.json` records the plan, training statistics and SHA-256 fingerprints
of the three base files and fitted tensors. The plan fingerprints normalized
inventory data, checked examples in order and the split seed as canonical
JSON with sorted keys and compact separators. Keep the original seed, inputs
and package versions with the study. Treat fingerprints and weights as
private. Weights may retain information from the examples.

The Python helper checks the base and update fingerprints before applying
the saved tensors. It returns a frozen CPU model and its tokenizer. To get
the next token for an invented question, run in the same environment

```python
from pathlib import Path

import torch

from englib.tuning import load_tuned, prompt

model, tokenizer = load_tuned(Path("/models/base"), Path("/study/update-01"))
prefix = prompt("What does revision B say about the panel label?")
ids = tokenizer.encode(prefix, add_special_tokens=False).ids
with torch.no_grad():
    logits = model(input_ids=torch.tensor([ids])).logits
    next_id = logits[0, -1].argmax().item()
print(tokenizer.decode([next_id], skip_special_tokens=False))
```

Use the same prompt and encoding when comparing base and updated predictions.
Fingerprints detect mismatches with the saved manifest. Protect the manifest
itself against tampering. Check proposed answers and their citations against
the source before relying on them.

## Train on application actions

`tune-operator` uses the same CPU fitting code for a different target. Give
it the source IDs from the [application corpus](corpus.md), so it can check
their training permissions and rebuild the examples before each run.

```sh
python3 -m englib swbpipe-kit prepare /path/to/new-kit
python3 -m englib tune-operator /path/to/new-kit/inventory.json \
  --manual guide --operations operations --interactions lessons
```

The default is a plan. The same explicit `--fit`, `--model` and `--output`
options enable a fit. With the invented kit the plan contains ten steps
for one epoch. Each question is compact, key-sorted JSON with application,
version, initial observation and preceding history. The target is the next
action as compact, key-sorted JSON. The tool fits tokens only. It never
executes predicted actions. Judge complete interactions with an independent
[operator evaluation](operator.md) before considering use.
