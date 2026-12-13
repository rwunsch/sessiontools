"""The Linux credential seam: `keychain.CredentialsFile` and how the route
picks it (`keychain.default_keychain`, `tokenfile.host_route`).

HARD LIMITS: no real credential is ever opened. Every `CredentialsFile`
here is built on an explicit tmp path, or on a tmp `CLAUDE_CONFIG_DIR` /
tmp HOME (the conftest's HOME is a scratch dir, and the autouse guard
imported below gives every test an EMPTY tmp `CLAUDE_CONFIG_DIR`). The
one test that builds the route's default asserts the path is under that
tmp dir before anything else. Every token is synthetic, and each test that
handles one asserts it is absent from every message it saw.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from platform_support import posix_modes
from test_account_use import (  # noqa: F401 - the autouse guard is imported to apply here
    World,
    _no_keychain_no_pass_no_claude,
    synthetic_token,
)

from sessiontools.account import keychain as kc
from sessiontools.account import registry as reg
from sessiontools.account import tokenfile as tf
from sessiontools.account import use as u


def item(token: str, **extra) -> bytes:
    data = json.loads(kc.render_item(token))
    data.update(extra)
    return json.dumps(data, separators=(",", ":")).encode()


def mode(path: Path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


@pytest.fixture
def cred(tmp_path) -> Path:
    folder = tmp_path / "claude"
    folder.mkdir(mode=0o700)
    return folder / ".credentials.json"


# --- where it lives -----------------------------------------------------------------------


def test_the_path_is_claude_config_dir_when_set(tmp_path):
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"), "HOME": str(tmp_path / "h")}
    assert kc.credentials_path(env) == tmp_path / "cfg" / ".credentials.json"


def test_the_path_is_home_dot_claude_when_unset(tmp_path):
    env = {"HOME": str(tmp_path / "h")}
    assert kc.credentials_path(env) == tmp_path / "h" / ".claude" / ".credentials.json"


def test_a_tilde_config_dir_expands_against_the_given_home(tmp_path):
    env = {"CLAUDE_CONFIG_DIR": "~/alt", "HOME": str(tmp_path)}
    assert kc.credentials_path(env) == tmp_path / "alt" / ".credentials.json"


def test_no_environ_is_the_process_rule_statusline_uses(monkeypatch, tmp_path):
    from sessiontools.statusline import config_dir
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "proc"))
    assert kc.claude_config_dir() == config_dir() == tmp_path / "proc"
    assert kc.CredentialsFile().path == tmp_path / "proc" / ".credentials.json"


def test_it_is_a_keychain():
    assert isinstance(kc.CredentialsFile("/nonexistent/x"), kc.Keychain)


# --- read ---------------------------------------------------------------------------------


def test_read_returns_the_bytes(cred):
    blob = item(synthetic_token())
    cred.write_bytes(blob)
    assert kc.CredentialsFile(cred).read() == blob


def test_read_drops_one_trailing_newline(cred):
    blob = item(synthetic_token())
    cred.write_bytes(blob + b"\n")
    assert kc.CredentialsFile(cred).read() == blob


def test_a_missing_file_is_no_such_item_exit_5(cred):
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(cred).read()
    assert caught.value.code == kc.EXIT_KEYCHAIN
    assert "no such item" in str(caught.value) and str(cred) in str(caught.value)


def test_an_empty_file_is_refused_exit_5(cred):
    cred.write_bytes(b"")
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(cred).read()
    assert caught.value.code == kc.EXIT_KEYCHAIN and "empty" in str(caught.value)


def test_a_directory_is_refused_exit_5(cred):
    cred.mkdir()
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(cred).read()
    assert caught.value.code == kc.EXIT_KEYCHAIN


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="root (or Windows, with no modes) reads a 0000 file")
def test_an_unreadable_file_is_exit_5_and_shows_no_content(cred):
    token = synthetic_token()
    cred.write_bytes(item(token))
    cred.chmod(0)
    try:
        with pytest.raises(kc.KeychainError) as caught:
            kc.CredentialsFile(cred).read()
    finally:
        cred.chmod(0o600)
    assert caught.value.code == kc.EXIT_KEYCHAIN and "unreadable" in str(caught.value)
    assert token not in str(caught.value)


# --- write --------------------------------------------------------------------------------


@posix_modes
def test_write_replaces_atomically_at_0600_and_leaves_no_temp(cred):
    cred.write_bytes(item(synthetic_token()))
    cred.chmod(0o644)                       # whatever it was, it ends private
    blob = item(synthetic_token(), mcpOAuth={"x": 1})
    kc.CredentialsFile(cred).write(blob)
    assert cred.read_bytes() == blob
    assert mode(cred) == 0o600
    assert sorted(p.name for p in cred.parent.iterdir()) == [".credentials.json"]


@posix_modes
def test_write_creates_a_missing_file_at_0600(cred):
    blob = item(synthetic_token())
    kc.CredentialsFile(cred).write(blob)
    assert cred.read_bytes() == blob and mode(cred) == 0o600


def test_write_goes_through_os_replace_in_the_same_dir(cred, monkeypatch):
    seen = []
    real = os.replace

    def spy(src, dst):
        seen.append((Path(src), Path(dst), mode(Path(src))))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    kc.CredentialsFile(cred).write(item(synthetic_token()))
    [(src, dst, src_mode)] = seen
    assert dst == cred and src.parent == cred.parent and src_mode == 0o600


def test_write_fsyncs_the_data(cred, monkeypatch):
    calls = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd) or real(fd))
    kc.CredentialsFile(cred).write(item(synthetic_token()))
    assert len(calls) >= 1


@pytest.mark.parametrize("blob", [b"", b"not json", b"[]", b'{"other": {}}',
                                  b'{"claudeAiOauth": "flat"}'])
def test_write_refuses_a_blob_with_no_claudeaioauth_and_changes_nothing(cred, blob):
    before = item(synthetic_token())
    cred.write_bytes(before)
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(cred).write(blob)
    assert caught.value.code == kc.EXIT_WRITE
    assert cred.read_bytes() == before
    assert sorted(p.name for p in cred.parent.iterdir()) == [".credentials.json"]


def test_a_failed_write_is_exit_6_leaves_the_file_and_no_temp(cred, monkeypatch):
    token = synthetic_token()
    before = item(synthetic_token())
    cred.write_bytes(before)

    def boom(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(cred).write(item(token))
    assert caught.value.code == kc.EXIT_WRITE
    assert token not in str(caught.value) and "sk-ant-" not in str(caught.value)
    assert cred.read_bytes() == before
    assert sorted(p.name for p in cred.parent.iterdir()) == [".credentials.json"]


def test_a_missing_dir_is_exit_6(tmp_path):
    with pytest.raises(kc.KeychainError) as caught:
        kc.CredentialsFile(tmp_path / "none" / ".credentials.json").write(
            item(synthetic_token()))
    assert caught.value.code == kc.EXIT_WRITE


def test_a_symlinked_file_is_written_at_its_target_and_the_link_kept(cred, tmp_path):
    real = tmp_path / "elsewhere.json"
    real.write_bytes(item(synthetic_token()))
    cred.symlink_to(real)
    blob = item(synthetic_token())
    kc.CredentialsFile(cred).write(blob)
    assert cred.is_symlink() and real.read_bytes() == blob and mode(real) == 0o600


def test_no_message_or_repr_carries_the_blob(cred):
    token = synthetic_token()
    route = kc.CredentialsFile(cred)
    route.write(item(token))
    texts = [route.describe(), repr(route), route.restore_line(cred.parent / "b.json")]
    for text in texts:
        assert token not in text and "sk-ant-" not in text


# --- the route ----------------------------------------------------------------------------


def test_default_keychain_is_security_on_darwin(monkeypatch):
    monkeypatch.setenv("USER", "someone")
    assert isinstance(kc.default_keychain("darwin"), kc.SecurityCLI)


@pytest.mark.parametrize("platform", ["linux", "linux2", "freebsd14"])
def test_default_keychain_is_the_credentials_file_elsewhere(platform, tmp_path):
    route = kc.default_keychain(platform, environ={"HOME": str(tmp_path)})
    assert isinstance(route, kc.CredentialsFile)
    assert route.path == tmp_path / ".claude" / ".credentials.json"


def test_default_keychain_reads_sys_platform_when_called(monkeypatch, tmp_path):
    monkeypatch.setattr(kc.sys, "platform", "linux")
    assert isinstance(kc.default_keychain(environ={"HOME": str(tmp_path)}),
                      kc.CredentialsFile)


def test_host_route_unset_on_linux_is_the_credentials_file_unread(monkeypatch, tmp_path):
    monkeypatch.setattr(kc.sys, "platform", "linux")
    home = tmp_path / "home"
    home.mkdir()
    route = u.host_route({"HOME": str(home)})
    assert isinstance(route, kc.CredentialsFile)
    # Under the scratch HOME handed in, never the real one.
    assert route.path == home / ".claude" / ".credentials.json"
    assert not route.path.exists()


def test_host_route_on_linux_follows_the_process_config_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(kc.sys, "platform", "linux")
    # The autouse guard set CLAUDE_CONFIG_DIR to an empty tmp dir.
    route = tf.host_route()
    assert isinstance(route, kc.CredentialsFile)
    assert route.path == Path(os.environ["CLAUDE_CONFIG_DIR"]) / ".credentials.json"


def test_a_given_keychain_still_wins_on_linux(monkeypatch, tmp_path):
    monkeypatch.setattr(kc.sys, "platform", "linux")
    fake = kc.FakeKeychain(b"{}")
    assert u.host_route({"HOME": str(tmp_path)}, keychain=fake) is fake


# --- restore line -------------------------------------------------------------------------


def test_the_restore_line_for_the_file_is_install_0600_quoted(tmp_path):
    folder = tmp_path / "a dir"
    folder.mkdir()
    route = kc.CredentialsFile(folder / ".credentials.json")
    line = u.restore_line(route, tmp_path / "back up.json")
    assert line == (f"install -m 600 '{tmp_path}/back up.json' "
                    f"'{folder}/.credentials.json'")
    assert "security" not in line


def test_the_restore_line_for_security_is_unchanged(tmp_path):
    line = u.restore_line(kc.SecurityCLI("admin", runner=lambda a, s: None),
                          tmp_path / "b.json")
    assert line.endswith("| /usr/bin/security -i")


# --- use, end to end, on a tmp credentials file -------------------------------------------


@pytest.fixture
def file_world(tmp_path) -> tuple[World, Path]:
    home = tmp_path / "home"
    home.mkdir()
    world = World(home)
    cred = tmp_path / "claude" / ".credentials.json"      # outside HOME: the
    cred.parent.mkdir(mode=0o700)                         # leak scan walks HOME
    cred.write_bytes(world.item)
    cred.chmod(0o600)
    world.keychain = kc.CredentialsFile(cred)
    return world, cred


def test_use_switches_a_tmp_credentials_file_backs_it_up_and_ledgers(file_world, capsys):
    world, cred = file_world
    assert world.run() == 0, world.text()
    assert kc.item_fp(cred.read_bytes()) == reg.fingerprint(world.token)
    assert json.loads(cred.read_bytes())["mcpOAuth"] == {"srv": {"k": "v"}}
    assert mode(cred) == 0o600
    [backup] = world.backups()
    assert backup.read_bytes() == world.item
    assert world.ledger.exists()
    assert f"credentials file {cred}" in world.text()
    world.assert_no_leak(capsys)


def test_a_failed_file_write_leaves_it_and_exits_6(file_world, capsys, monkeypatch):
    world, cred = file_world

    def boom(src, dst):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(os, "replace", boom)
    assert world.run() == u.EXIT_RESTORED
    assert cred.read_bytes() == world.item
    assert sorted(p.name for p in cred.parent.iterdir()) == [".credentials.json"]
    world.assert_no_leak(capsys)
