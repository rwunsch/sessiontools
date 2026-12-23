"""Owner-only folders: sessionplatform.private, imported when first used.

Hooks run sessiontools under a bare `python3 -I` that may lack the kit's
packages (test_busy: a bare interpreter still resolves), so a module on a
hook's path must not import sessionplatform at load time. Here the import is
deferred to the call; with no sessionplatform the call is what it always was,
`mkdir` with mode 0700 (which is right on POSIX; Windows always has the kit).
"""

from __future__ import annotations

import os
from pathlib import Path


def make(path: str | os.PathLike[str], parents: bool = False, exist_ok: bool = False) -> None:
    """Path.mkdir(mode=0o700, parents=..., exist_ok=...), through sessionplatform when it is there."""
    try:
        from sessionplatform import private
    except ImportError:
        Path(path).mkdir(mode=0o700, parents=parents, exist_ok=exist_ok)
        return
    private.make(path, parents=parents, exist_ok=exist_ok)


def mkdir(path: str | os.PathLike[str]) -> None:
    """os.mkdir(path, 0o700), through sessionplatform when it is there."""
    try:
        from sessionplatform import private
    except ImportError:
        os.mkdir(path, 0o700)
        return
    private.mkdir(path)
