"""Which service manager runs tools' jobs off macOS: systemd's user manager.

Each agent verb (`session pane-state agent`, `session default-model agent`)
keeps its launchd path for macOS exactly as it was and asks `systemd_user()`
everywhere else. That is sessionplatform's `current()`, kept only when it
is systemd --user: a host with neither manager (or with launchd forced off
macOS) gets None, and the verb refuses with NEITHER.

Tests point SESSIONPLATFORM_SYSTEMCTL at a fake (conftest fences the real
one off), and force the manager with SESSIONPLATFORM_SERVICE_MANAGER.
"""

from __future__ import annotations

from sessionplatform.services import NoManager, SystemdUser, current

#: The refusal's words when there is no manager to run a job.
NEITHER = "needs launchd (macOS) or systemd --user (Linux), and this host has neither"


def systemd_user() -> SystemdUser | None:
    """systemd's user manager when it is this host's service manager, else None."""
    try:
        mgr = current()
    except NoManager:
        return None
    return mgr if isinstance(mgr, SystemdUser) else None
