"""`session pane-state agent on|off|status` on Linux: a systemd user service.

No test runs a real systemctl or launchctl. The `sd` fixture points
SESSIONPLATFORM_SYSTEMCTL at a FakeSystemctl (tests/_fakesystemctl.py, the
copy of sessionplatform's) and replaces `_launchctl` with a double that fails
the test if anything calls it. HOME is fresh per test (conftest), so the
unit lands under a scratch ~/.config/systemd/user.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from _fakesystemctl import FakeSystemctl

from sessiontools import cli, pane_state, service_file, settings
from sessiontools import pane_state_agent as agent

UNIT = f"{agent.LABEL}.service"
CHANGING = {"daemon-reload", "enable", "disable", "start", "stop", "restart"}


def executable(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def sd(monkeypatch, tmp_path):
    """A fake systemctl, a fake tmux on PATH, Linux assumed, launchctl forbidden."""
    fake = FakeSystemctl(tmp_path)
    monkeypatch.setenv("SESSIONPLATFORM_SYSTEMCTL", str(fake.program))
    monkeypatch.setenv("SESSIONPLATFORM_SERVICE_MANAGER", "systemd")
    tools = tmp_path / "tools"
    executable(tools / "tmux")
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(agent, "_macos", lambda: False)
    monkeypatch.setattr(agent, "POLL", 0.0)
    monkeypatch.setattr(agent, "PROOF_WAIT", 0.2)

    def no_launchctl(*a):
        pytest.fail(f"launchctl ran on the systemd branch: {a}")

    monkeypatch.setattr(agent, "_launchctl", no_launchctl)
    return fake


def run(argv, capsys) -> tuple[int, str, str]:
    rc = cli.main(["pane-state", "agent", *argv])
    out = capsys.readouterr()
    return rc, out.out, out.err


def unit_path() -> Path:
    return Path(os.environ["HOME"]) / ".config/systemd/user" / UNIT


def verbs(fake) -> list[str]:
    return [c[1] for c in fake.calls()]


def take_lock(pid: int) -> None:
    path = pane_state.lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"pid {pid} on testhost since 2030-12-08T12:34:56Z\n", encoding="utf-8")


def running(fake, pid: int = 4242) -> None:
    fake.unit(agent.LABEL, ActiveState="active", SubState="running", MainPID=str(pid))


# --- status: the crash this replaces ----------------------------------------------------

def test_status_reads_systemd_and_never_launchctl(sd, capsys):
    running(sd)
    take_lock(4242)
    unit_path().parent.mkdir(parents=True)
    unit_path().write_text("[Service]\nExecStart=/x/bin/session pane-state watch\n", encoding="utf-8")
    rc, out, err = run(["status"], capsys)
    assert rc == 0, out + err
    assert f"unit   {unit_path()} (present)" in out
    assert "runs   /x/bin/session pane-state watch" in out
    assert "loaded True, pid 4242" in out
    assert "held by the loaded job" in out
    assert "launchctl" not in out + err and "plist" not in out


def test_status_json_names_the_manager_and_the_unit(sd, capsys):
    rc, out, _ = run(["status", "--json"], capsys)
    assert rc == 0
    s = json.loads(out)
    assert s["manager"] == "systemd" and s["label"] == agent.LABEL
    assert s["unit"] == str(unit_path()) and s["unit_present"] is False
    assert s["loaded"] is False and s["pid"] is None
    assert s["lock"]["held"] is False
    assert "legacy" not in s and "plist" not in s


def test_status_when_systemd_cannot_be_reached_is_one_line_exit_1(sd, capsys):
    sd.state["nobus"] = True
    sd.save()
    rc, _, err = run(["status"], capsys)
    assert rc == 1
    assert err.startswith(f"{agent.PROG} status: systemd --user cannot be reached")
    assert len(err.strip().splitlines()) == 1 and "Traceback" not in err


@pytest.mark.parametrize("verb", [["on"], ["off"], ["status"]])
def test_neither_launchd_nor_systemd_refuses_exit_2(sd, capsys, monkeypatch, verb):
    monkeypatch.setattr(agent, "_systemd", lambda: None)
    rc, out, err = run(verb, capsys)
    assert rc == 2 and out == ""
    assert "launchd (macOS) or systemd --user (Linux)" in err
    assert sd.calls() == []


# --- on ---------------------------------------------------------------------------

def test_on_installs_the_unit_restarts_it_and_proves_the_job_holds_the_lock(sd, capsys):
    running(sd)
    take_lock(4242)
    rc, out, err = run(["on"], capsys)
    assert rc == 0, out + err
    text = unit_path().read_text(encoding="utf-8")
    assert f"ExecStart={agent.session_bin()} pane-state watch" in text
    assert "Restart=always" in text and f"RestartSec={agent.THROTTLE}" in text
    assert f"StandardOutput=append:{agent.log_path()}" in text
    assert f"StandardError=append:{agent.log_path()}" in text
    assert "WantedBy=default.target" in text
    assert "Environment=PATH=" in text
    assert [c for c in sd.calls() if c[1] in CHANGING] == [
        ["--user", "daemon-reload"],
        ["--user", "disable", "--now", UNIT],
        ["--user", "enable", "--now", UNIT],
    ]
    assert f"unit   {unit_path()}" in out
    assert f"on     {agent.LABEL}: pid 4242 holds {pane_state.lock_path()}" in out
    assert "launchctl" not in out + err
    assert agent.log_path().parent.is_dir()


def test_on_writes_a_service_file_without_the_aqua_note(sd, capsys):
    running(sd)
    take_lock(4242)
    rc, _, _ = run(["on"], capsys)
    assert rc == 0
    rec = json.loads((settings.services_dir() / "pane-state.json").read_text(encoding="utf-8"))
    assert rec["label"] == agent.LABEL and rec["enabled"] is True
    assert "note" not in rec
    assert service_file.check(rec) == []


def test_on_exits_1_when_the_job_never_takes_the_lock(sd, capsys):
    rc, out, _ = run(["on"], capsys)
    assert rc == 1
    assert "did not take the watch lock" in out


def test_on_exits_1_when_enable_fails(sd, capsys):
    sd.state["enable_rc"] = 1
    sd.save()
    rc, out, _ = run(["on"], capsys)
    assert rc == 1
    assert f"systemd: enable --now {UNIT} failed (1)" in out


def test_on_refuses_a_foreign_holder(sd, capsys):
    fd = pane_state.acquire(pane_state.lock_path())
    try:
        rc, _, err = run(["on"], capsys)
    finally:
        os.close(fd)
    assert rc == 2 and "not by the loaded" in err
    assert not set(verbs(sd)) & CHANGING
    assert not unit_path().exists()


def test_on_dry_run_prints_the_unit_and_changes_nothing(sd, capsys):
    rc, out, err = run(["on", "--dry-run"], capsys)
    assert rc == 0, out + err
    assert f"unit   would write {unit_path()}:" in out
    assert "Restart=always" in out
    assert f"service would write {service_file.path(agent.SERVICE)}:" in out
    assert f"systemd would: daemon-reload, disable --now {UNIT}, then enable --now {UNIT}" in out
    assert "no systemctl verb that changes anything ran" in out
    assert "launchctl" not in out
    assert not set(verbs(sd)) & CHANGING
    assert not unit_path().exists() and not settings.services_dir().exists()


def test_on_skips_the_launchd_retire(sd, capsys):
    running(sd)
    take_lock(4242)
    _, out, _ = run(["on"], capsys)
    assert "retire" not in out


# --- off --------------------------------------------------------------------------

def test_off_disables_removes_the_unit_and_writes_the_file_disabled(sd, capsys):
    running(sd)
    unit_path().parent.mkdir(parents=True)
    unit_path().write_text("[Service]\n", encoding="utf-8")
    rc, out, err = run(["off"], capsys)
    assert rc == 0, out + err
    assert not unit_path().exists()
    assert [c for c in sd.calls() if c[1] in CHANGING] == [
        ["--user", "disable", "--now", UNIT], ["--user", "daemon-reload"]]
    assert f"off    {agent.LABEL} (stopped); unit removed: {unit_path()}" in out
    rec = json.loads((settings.services_dir() / "pane-state.json").read_text(encoding="utf-8"))
    assert rec["enabled"] is False
    assert "launchctl" not in out + err and "retire" not in out


def test_off_when_not_loaded_says_so(sd, capsys):
    rc, out, _ = run(["off"], capsys)
    assert rc == 0
    assert f"off    {agent.LABEL} (was not loaded)" in out


def test_off_dry_run_changes_nothing(sd, capsys):
    running(sd)
    unit_path().parent.mkdir(parents=True)
    unit_path().write_text("[Service]\n", encoding="utf-8")
    rc, out, _ = run(["off", "--dry-run"], capsys)
    assert rc == 0
    assert f"systemd would: disable --now {UNIT} (loaded)" in out
    assert f"unit   would remove {unit_path()} (present)" in out
    assert unit_path().exists()
    assert not set(verbs(sd)) & CHANGING
