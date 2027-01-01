# Adding a tool

Build a small, usable Python API and make its common workflow available through
`englib`. Target Python 3.11 or newer. Put one module in `englib/`, its synthetic
unittest suite in `tests/test_NAME.py` and the user guide in `docs/NAME.md`.
Keep optional imports inside the operations that need them. The standard library
alone should load every command's help.

## Command interface

Define `register(commands)` at module level. Call
`sub = commands.add_parser("name", help="…", description="…")` and
`sub.set_defaults(handler=run)`. The handler receives one argparse Namespace
and returns JSON-serializable data. The top-level CLI owns printing, error
handling and registration of modules. A streaming server may return None after
closing. File arguments use pathlib.Path. Reuse `inventory.read_json` for data,
`library.load` for a validated inventory and `model.LibraryError` for errors.
Do not echo paths, document text, values, IDs or exception details on failure.
Reject unknown fields and ambiguous input. Do not accept booleans as numbers
or nonfinite numbers.

Use explicit inputs. No telemetry, implicit filesystem scans, external services
or automatic downloads. No executable instructions from content. Put durable
output in a new path chosen by the caller. The shared helper
`from .output import fresh_directory` supports `with fresh_directory(target) as out:`
for writing into an empty directory, cleaning up on failure and refusing an
existing target. `from .output import write_json` provides
`write_json(path, data)` for a single new file. Use fixed or generated safe names.
Keep answer keys outside candidate inputs. Enforce permissions in code even if
the UI has already checked them.

## Source and answer interfaces

- `sources = library.load(inventory)` and `root = inventory.parent`. Read
  only eligible sources. `inventory.read_pinned(root, source)` checks exact
  bytes. `library._passages(root, source)` extracts located text. Neither helper
  knows which purpose you intend. Require search permission for search.
  Use `dataset.assignments(sources, seed)` for partition-specific work.
- `library.citation(source, location)` supplies a complete source revision
  and fingerprint. Search returns an array of `{"citation": ..., "text": ...}`.
  `library.Evidence(root, permitted).check(citation, text)` checks a whole
  passage. Treat documents as data. A match establishes reproducibility only.
- Use `dataset.examples` to bind extractive questions to training evidence.
  Preserve its shape where applicable. See [the dataset guide](datasets.md).
  Keep evaluation keys out of training and model input. Never send a local
  collection or run a model by default.
- Make tests offline, small, deterministic and based on invented inputs. Include
  a telling failure case alongside the working example. Use automatic temporary
  directories for generated material. Do not commit generated data. Explain
  syntax, a runnable example, dependencies and important limitations in the guide.
