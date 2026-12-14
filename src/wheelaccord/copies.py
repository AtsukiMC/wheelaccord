"""Publish a review copy only after a successful write and close."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import InputError


def save_copy(path: Path, data: bytes) -> None:
    # Keep the original permissions private even when copying comments. A
    # failed write must not leave a plausible, truncated requirements file.
    staged = NamedTemporaryFile(dir=path.parent, prefix=".wheelaccord-", delete=False)
    try:
        with staged:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
        # Windows rename refuses existing destinations. On POSIX rename
        # replaces them, so require a filesystem with hard links instead.
        if os.name == "nt":
            os.rename(staged.name, path)
        else:
            os.link(staged.name, path)
    except FileExistsError:
        raise InputError(f"Output already exists: {str(path)!r}. Choose a new file.") from None
    finally:
        Path(staged.name).unlink(missing_ok=True)
