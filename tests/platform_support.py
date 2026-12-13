"""What a test needs from the host that Windows does not have, said once.

A test that drives a POSIX program (`/bin/sh`, `true`, `sleep`) or a `#!` script
cannot run on Windows: it is SKIPPED there, with the program named. Nothing here
acts on a POSIX host.

- `posix_only_reason(args, kwargs)`: why a subprocess call cannot start on
  Windows because it names a POSIX-only program, or None. `conftest.py` calls it
  for every `Popen` on Windows and skips the test when it answers.
- `executable_script_reason(path, mode)`: the same for `os.chmod` making a `#!`
  stub executable; `conftest.py` skips the test on Windows when it answers.
- `have_tmux()`: whether the tmux tests can run (see its docstring).
- `needs_ps`: marker for a test that reads the real `ps` table (no `ps` on Windows).
- `unix_sockets`: marker for a test that binds or connects an AF_UNIX socket.
- `posix_modes`: marker for a test that asserts file modes or owners, which
  Windows has not (`stat` there knows the read-only bit alone).
- `mkfifo(path)` and `utime_nofollow(path, times)`: `os.mkfifo` (a skip where there
  is none) and `os.utime(..., follow_symlinks=False)` (without the flag where the
  host cannot take it).
- `mkdirs(path)`, `read_text(path)` and `write_text(path, text)`: make a directory tree, read and write a
  file at any length, through `sessionplatform.paths.native` (a Windows path
  of 248 characters or more needs the `\\\\?\\` form).
"""

from __future__ import annotations

import os
import socket
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from sessionplatform.paths import native

#: Programs the suite starts by bare name that Windows has not.
POSIX_TOOLS = frozenset({"sh", "bash", "true", "false", "sleep", "cat", "env", "kill", "chmod"})

needs_ps = pytest.mark.skipif(
    shutil.which("ps") is None,
    reason="reads the real process table, which sessiontools.procs takes from `ps`; "
           "there is none on Windows")

unix_sockets = pytest.mark.skipif(
    not hasattr(socket, "AF_UNIX"),
    reason="needs AF_UNIX sockets; this Python has none on Windows (the web front door "
           "and its room sockets are unix-socket only)")

posix_modes = pytest.mark.skipif(
    not hasattr(os, "getuid"),
    reason="asserts POSIX file modes or owners; hostperm.posix_perms() is False here, so the product makes those checks a no-op")


def _argv0(args: Sequence[object], kwargs: Mapping[str, object]) -> str | None:
    argv = args[0] if args else kwargs.get("args")
    if isinstance(argv, (str, bytes, os.PathLike)) and not isinstance(argv, (list, tuple)):
        first = os.fspath(argv)
        text = first.decode() if isinstance(first, bytes) else first
        return text.split()[0] if kwargs.get("shell") and text.split() else text
    if isinstance(argv, Sequence) and argv:
        first = os.fspath(argv[0]) if isinstance(argv[0], (str, bytes, os.PathLike)) else None
        return first.decode() if isinstance(first, bytes) else first
    return None


def _shebang(path: str) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(2) == b"#!"
    except OSError:
        return False


def posix_only_reason(args: Sequence[object], kwargs: Mapping[str, object], *,
                      windows: bool = os.name == "nt") -> str | None:
    """Why the subprocess call (ARGS, KWARGS as given to `Popen`) cannot start on
    Windows, or None. WINDOWS=False (a POSIX host) always answers None."""
    if not windows or kwargs.get("shell"):
        return None
    argv0 = _argv0(args, kwargs)
    if not argv0:
        return None
    env = kwargs.get("env")
    path = (env if isinstance(env, Mapping) else os.environ).get("PATH", os.defpath)
    if argv0.startswith("/"):
        if not os.path.exists(argv0):
            return f"runs {argv0}, which Windows has not"
        return f"runs a #! script ({argv0}), which Windows cannot execute" if _shebang(argv0) else None
    if os.sep in argv0 or "\\" in argv0:
        return f"runs a #! script ({argv0}), which Windows cannot execute" if _shebang(argv0) else None
    for folder in path.split(os.pathsep):
        candidate = os.path.join(folder, argv0)
        if folder and os.path.isfile(candidate) and _shebang(candidate):
            return f"runs a #! script ({argv0}), which Windows cannot execute"
    if argv0 in POSIX_TOOLS and shutil.which(argv0, path=path) is None:
        return f"runs {argv0}, a POSIX program that Windows has not"
    return None


def process_table():
    """`procs.table()` for a test that needs this process in it: a skip where
    there is no `ps` (Windows), the table everywhere else."""
    from sessiontools import procs
    if shutil.which("ps") is None:
        pytest.skip(needs_ps.kwargs["reason"])
    return procs.table()


def have_tmux() -> bool:
    """A tmux this product drives is installed: tmux on PATH, on a host with
    user ids. Windows has no native tmux (the product's own `tmux.sockets`
    answers [] there), so a tmux that an MSYS install puts on PATH is not one."""
    return shutil.which("tmux") is not None and hasattr(os, "getuid")


def executable_script_reason(path: object, mode: int, *, windows: bool = os.name == "nt") -> str | None:
    """Why `os.chmod(PATH, MODE)` is a test making a `#!` script executable, which
    Windows cannot run (it has no exec bit and no `#!`): the stubs the suite puts
    on PATH are such scripts. None on a POSIX host or for any other chmod."""
    if not windows or not mode & 0o111 or not isinstance(path, (str, bytes, os.PathLike)):
        return None
    return f"makes a #! script executable ({os.fsdecode(path)}), which Windows cannot run" \
        if _shebang(os.fsdecode(path)) else None


def mkfifo(path: str | os.PathLike[str], mode: int = 0o666) -> None:
    """`os.mkfifo`, or a SKIP where the host has no named pipes in the file system."""
    if not hasattr(os, "mkfifo"):
        pytest.skip("needs os.mkfifo: Windows has no named pipes in the file system")
    os.mkfifo(path, mode)


def utime_nofollow(path: str | os.PathLike[str], times: tuple[float, float]) -> None:
    """`os.utime(path, times, follow_symlinks=False)` where the host can set a
    link's own times, else on what the link names (Windows)."""
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, times, follow_symlinks=False)
    else:
        os.utime(path, times)


def mkdirs(path: str | os.PathLike[str]) -> Path:
    """PATH and its parents, at any length; the Path itself, as given."""
    os.makedirs(native(path), exist_ok=True)
    return Path(path)


def read_text(path: str | os.PathLike[str]) -> str:
    """PATH's text (UTF-8), at any length."""
    with open(native(path), encoding="utf-8") as handle:
        return handle.read()


def write_text(path: str | os.PathLike[str], text: str) -> Path:
    """TEXT (UTF-8) into PATH, its folder made first, at any length."""
    mkdirs(Path(path).parent)
    with open(native(path), "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return Path(path)
