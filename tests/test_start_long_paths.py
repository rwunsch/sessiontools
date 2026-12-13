"""The start writers open every path through `native`, so one of 260 characters or
more (the deep TEMP of the Windows suite) still opens.

A Linux run can only simulate this: `native` is replaced by a recorder that
returns the path unchanged, and the test asserts each file the writer makes was
handed to it. That the real `native` gives the `\\\\?\\` form is
sessionplatform's own test; what is checked here is that no writer bypasses it.
"""

from __future__ import annotations

import os

import pytest
from start_support import make_agents_root

from sessiontools.start import agents, boot_identity, context, holders, identity, record


@pytest.fixture
def seen(monkeypatch):
    calls: list[str] = []

    def recorder(path):
        calls.append(os.fspath(path))
        return os.fspath(path)

    for module in (boot_identity, context, holders, identity, record):
        monkeypatch.setattr(module, "native", recorder)
    return calls


def test_the_birth_settings_are_written_through_native(tmp_path, seen):
    session_dir = str(tmp_path / "s")
    path = identity.write_birth_settings(session_dir, {"agent": "scout"})
    assert path in seen
    assert any(p.startswith(path) and p.endswith(".tmp") for p in seen)       # the temp file
    assert os.path.dirname(path) in seen                                       # the folder


def test_the_session_dir_and_its_id_anchor_are_made_through_native(tmp_path, seen):
    agent = agents.resolve_agent("scout", root=make_agents_root(tmp_path))
    ident = identity.mint_identity(agent, root=str(tmp_path / "root"))
    assert ident.session_dir in seen
    assert os.path.join(ident.session_dir, "session-id") in seen


def test_the_identity_block_is_written_through_native(tmp_path, seen):
    (tmp_path / "s").mkdir()
    path = boot_identity.write_block(tmp_path / "s", "text\n")
    assert os.fspath(path.parent) in seen and os.fspath(path) in seen


def test_a_claim_is_written_through_native(tmp_path, seen):
    env = {"SESSION_STATE_DIR": str(tmp_path / "state"),
           "SESSION_SIDECAR_DIR": str(tmp_path / "sidecars")}
    path = holders.write_claim("scout", {"pid": 1}, env)
    assert os.fspath(path) in seen and os.fspath(path.parent) in seen


def test_a_private_file_and_a_record_are_created_through_native(tmp_path, seen):
    target = str(tmp_path / "private.txt")
    context.write_private_file(target, "x")
    assert target in seen
    new = str(tmp_path / "new.txt")
    record._write_new(new, "y")
    assert new in seen
