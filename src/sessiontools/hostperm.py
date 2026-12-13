"""File ownership, file modes and open flags, where the host may have none.

Windows has no uid, no 0600 and no O_NOFOLLOW: `os.getuid` is not there,
`st_mode` carries only the read-only bit, and `os.open` takes no flag that
refuses a link. These helpers give each question one answer on every host,
so the call sites stay as they were on POSIX and say nothing about Windows.

On POSIX they are exactly the checks the call sites made before:
`owned_by_me(info)` is `info.st_uid == os.getuid()`, `mode_is(info, 0o600)` is
`stat.S_IMODE(info.st_mode) == 0o600`.

On Windows (no `os.getuid`) the owner and the mode cannot be read with the
standard library, so they are NOT checked: `owned_by_me` and `mode_is` answer
True, `private_dir`-style questions are left to the folder's inherited ACL (a
user's profile is readable by that user, SYSTEM and administrators only). A
file's regular-file-ness, existence and content are still checked by the
callers. This is a smaller guarantee than on POSIX, not an equal one.

`NOFOLLOW`, `NONBLOCK` and `BINARY` are the open flags, `0` where the host has
none; a caller that needs "no link" on a host without NOFOLLOW checks with
`lstat` first, as every caller here already does. BINARY matters on Windows:
`os.open` without it opens in text mode, which rewrites CRLF and ends the
file at a ^Z.
"""

from __future__ import annotations

import os
import stat

__all__ = ["BINARY", "NOFOLLOW", "NONBLOCK", "can_fsync_dir", "launchd_domain", "mode_is",
           "owned_by_me", "posix_perms", "uid"]

NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
NONBLOCK: int = getattr(os, "O_NONBLOCK", 0)
BINARY: int = getattr(os, "O_BINARY", 0)


def posix_perms() -> bool:
    """True where file owners and mode bits mean something (a host with a uid)."""
    return hasattr(os, "getuid")


def uid() -> int | None:
    """This process's uid, or None on a host that has none."""
    return os.getuid() if hasattr(os, "getuid") else None


def owned_by_me(info: os.stat_result) -> bool:
    """INFO's file belongs to this user (always True where there is no uid)."""
    return info.st_uid == os.getuid() if hasattr(os, "getuid") else True


def mode_is(info: os.stat_result, want: int) -> bool:
    """INFO's permission bits are exactly WANT (always True where there are none)."""
    return stat.S_IMODE(info.st_mode) == want if hasattr(os, "getuid") else True


def can_fsync_dir() -> bool:
    """A directory can be opened and fsynced to make a rename in it durable. Not on
    Windows: `os.open` of a folder is refused there, and NTFS journals the rename."""
    return os.name != "nt"


def launchd_domain() -> str:
    """launchd's per-user domain, `gui/<uid>`. launchd exists only on macOS, so a
    host with no uid never reaches it: it still gets a well-formed name (`gui/0`)."""
    return f"gui/{os.getuid() if hasattr(os, 'getuid') else 0}"
