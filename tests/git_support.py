"""Hermetic git for test FIXTURES: the caller's git config never reaches them (ST-161).

A fixture that shells out to `git init` / `git commit` with the caller's
environment reads the caller's config. On one developer's host a
global `core.hooksPath` ran their pre-commit inside `test_export_ignore`'s fixture
and all 39 parametrised cases ERRORed; on another host the same hostile config
ERRORed 63 tests across four modules (repro-001).

`hermetic_env()` is the environ such a fixture runs git under: the caller's
environ with every inherited `GIT_*` dropped (GIT_DIR, GIT_CONFIG_COUNT and
friends: a keyed seat injects a signing block that way), then

- GIT_CONFIG_GLOBAL=/dev/null: no ~/.gitconfig, no $XDG_CONFIG_HOME/git/config;
- GIT_CONFIG_NOSYSTEM=1: no /etc/gitconfig;
- XDG_CONFIG_HOME=/dev/null: no DEFAULT $XDG_CONFIG_HOME/git/ignore or
  .../attributes, which git reads even with no global config at all
  (measured: a `*` in ~/.config/git/ignore hid every file from `git status`
  under GIT_CONFIG_GLOBAL=/dev/null);
- a fixed author and committer, so a commit needs no config.

`HOOKS_OFF` goes on the git command line too, belt and braces: no hook runs
in a fixture's repo, whatever its template installed.

This is for the TEST's own git, never the product's: a test of the
product's env handling (test_reap_act's inherited GIT_DIR case) sets that
env on purpose and must keep it.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping


def _blanks() -> tuple[str, str]:
    """(an empty FILE, an empty FOLDER) to name where POSIX names /dev/null. On
    POSIX that is /dev/null itself, twice. Windows' `nul` is a device, not a
    folder: git cannot take it as `core.hooksPath` or as the folder
    `$XDG_CONFIG_HOME/git` lies in, so there the two are real, empty and
    made once per run."""
    if os.name != "nt":
        return os.devnull, os.devnull
    root = tempfile.mkdtemp(prefix="st-git-blank-")
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    blank_file = os.path.join(root, "empty")
    open(blank_file, "w", encoding="utf-8").close()
    blank_dir = os.path.join(root, "dir")
    os.mkdir(blank_dir)
    return blank_file, blank_dir


BLANK_FILE, BLANK_DIR = _blanks()

HOOKS_OFF = ("-c", f"core.hooksPath={BLANK_DIR}")

HERMETIC = {
    "GIT_CONFIG_GLOBAL": BLANK_FILE,
    "GIT_CONFIG_NOSYSTEM": "1",
    "XDG_CONFIG_HOME": BLANK_DIR,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def hermetic_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """`environ` (default os.environ) minus every GIT_*, plus HERMETIC."""
    base = os.environ if environ is None else environ
    return {k: v for k, v in base.items() if not k.startswith("GIT_")} | HERMETIC


class GitFailed(subprocess.CalledProcessError):
    """A `git` fixture call that failed: the usual CalledProcessError, whose text
    also holds git's own stderr, its working folder and that folder's length (a
    bare "exit status 128" names no cause)."""

    def __init__(self, cause: subprocess.CalledProcessError, cwd: object) -> None:
        super().__init__(cause.returncode, cause.cmd, cause.output, cause.stderr)
        self.cwd = cwd

    def __str__(self) -> str:
        err = self.stderr.decode("utf-8", "replace") if isinstance(self.stderr, bytes) else self.stderr
        where = "" if self.cwd is None else f" in {os.fspath(self.cwd)} ({len(os.fspath(self.cwd))} characters)"
        return f"{super().__str__()}{where}\n--- git stderr ---\n{err or '(none captured)'}"


def with_git_stderr(run):
    """`subprocess.run` that raises GitFailed, not a bare CalledProcessError, when
    a `git` command fails with check=True."""
    def wrapped(*args, **kwargs):
        try:
            return run(*args, **kwargs)
        except subprocess.CalledProcessError as error:
            argv = error.cmd
            first = argv[0] if isinstance(argv, (list, tuple)) and argv else argv
            if isinstance(first, str) and os.path.basename(first).lower() in ("git", "git.exe") \
                    and not isinstance(error, GitFailed):
                raise GitFailed(error, kwargs.get("cwd")) from error
            raise
    return wrapped
