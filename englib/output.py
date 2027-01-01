"""Create local output without overwriting a user's files."""

from __future__ import annotations

import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path

from .model import LibraryError


@contextmanager
def fresh_directory(target: Path):
    """Reserve a new leaf in an existing folder, removing incomplete work on failure."""
    try:
        target.mkdir(mode=0o700)
    except OSError:
        raise LibraryError("Choose a new output directory in an existing folder") from None
    try:
        yield target
    except BaseException:
        shutil.rmtree(target)
        raise


def write_json(path: Path, data: object) -> None:
    text = json.dumps(data, allow_nan=False, indent=2, sort_keys=True) + "\n"
    try:
        fd = os.open(path, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600)
    except OSError:
        raise LibraryError("Cannot create output file, choose an unused local path") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
    except OSError:
        path.unlink(missing_ok=True)
        raise LibraryError("Could not finish writing JSON output") from None
