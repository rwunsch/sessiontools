"""`hostperm`: owner, mode and open flags on a host that may have none.

Windows is SIMULATED here (`delattr(os, "getuid")`); the real host's answers
are the VM suite's to confirm.
"""

from __future__ import annotations

import os

import pytest

from sessiontools import hostperm
from sessiontools.account import registry as reg
from sessiontools.start import secrets


@pytest.fixture
def no_uid(monkeypatch):
    monkeypatch.delattr(os, "getuid")
    assert not hasattr(os, "getuid")


def _file(tmp_path, mode):
    path = tmp_path / "f"
    path.write_text("x", encoding="utf-8")
    path.chmod(mode)
    return path


def test_on_posix_the_owner_and_the_mode_are_the_old_checks(tmp_path, monkeypatch):
    path = _file(tmp_path, 0o600)
    info = os.stat(path)
    assert hostperm.posix_perms() and hostperm.uid() == os.getuid()
    assert hostperm.owned_by_me(info) and hostperm.mode_is(info, 0o600)
    assert not hostperm.mode_is(info, 0o644)
    monkeypatch.setattr(os, "getuid", lambda: info.st_uid + 1)
    assert not hostperm.owned_by_me(info)


def test_with_no_uid_nothing_can_be_judged_so_nothing_is_refused(tmp_path, no_uid):
    info = os.stat(_file(tmp_path, 0o644))
    assert not hostperm.posix_perms() and hostperm.uid() is None
    assert hostperm.owned_by_me(info) and hostperm.mode_is(info, 0o600)


def test_the_launchd_domain_is_well_formed_with_or_without_a_uid(no_uid):
    assert hostperm.launchd_domain() == "gui/0"


def test_the_launchd_domain_is_the_users_on_posix():
    assert hostperm.launchd_domain() == f"gui/{os.getuid()}"


def test_the_private_file_rule_is_the_modes_on_posix_and_a_regular_file_without(tmp_path, monkeypatch):
    path = _file(tmp_path, 0o644)
    assert reg._private_check(str(path)) == "mode 0644, not 0600"
    assert not secrets.is_private(str(path))
    monkeypatch.delattr(os, "getuid")
    assert reg._private_check(str(path)) is None
    assert secrets.is_private(str(path))
    assert reg._private_check(str(tmp_path)) == "not a regular file"
    assert reg._private_check(str(tmp_path / "gone")) == "no such file"


def test_an_open_flag_is_zero_where_the_os_has_none():
    assert hostperm.NOFOLLOW == getattr(os, "O_NOFOLLOW", 0)
    assert hostperm.NONBLOCK == getattr(os, "O_NONBLOCK", 0)
    assert hostperm.BINARY == getattr(os, "O_BINARY", 0)
