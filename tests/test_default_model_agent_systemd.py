"""`session default-model agent on|off|status` on Linux: a systemd path unit
that starts a oneshot service, both named after the label.

No test runs a real systemctl or launchctl: the `sd` fixture points
SESSIONPLATFORM_SYSTEMCTL at a FakeSystemctl and replaces `_launchctl` with
a double that fails the test. HOME is fresh per test (conftest), so the
units land under a scratch ~/.config/systemd/user.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from _fakesystemctl import FakeSystemctl

from sessiontools import cli, service_file, settings
from sessiontools import default_model as dm
from sessiontools import default_model_agent as agent
from sessiontools import default_model_watch as dmw

PATH_UNIT = f"{agent.LABEL}.path"
SERVICE_UNIT = f"{agent.LABEL}.service"
CHANGING = {"daemon-reload", "enable", "disable", "start", "stop", "restart"}


@pytest.fixture
def sd(monkeypatch, tmp_path):
    fake = FakeSystemctl(tmp_path)
    monkeypatch.setenv("SESSIONPLATFORM_SYSTEMCTL", str(fake.program))
    monkeypatch.setenv("SESSIONPLATFORM_SERVICE_MANAGER", "systemd")
    monkeypatch.setattr(agent, "_macos", lambda: False)
    monkeypatch.setattr(dmw, "session_bin", lambda environ=None: Path("/opt/st/bin/session"))

    def no_launchctl(*a):
        pytest.fail(f"launchctl ran on the systemd branch: {a}")

    monkeypatch.setattr(agent, "_launchctl", no_launchctl)
    return fake


def run(argv, capsys) -> tuple[int, str, str]:
    rc = cli.main(["default-model", "agent", *argv])
    out = capsys.readouterr()
    return rc, out.out, out.err


def unit_dir() -> Path:
    return Path(os.environ["HOME"]) / ".config/systemd/user"


def changing(fake) -> list[list[str]]:
    return [c for c in fake.calls() if c[1] in CHANGING]


def path_active(fake) -> None:
    fake.state["units"][PATH_UNIT] = {"LoadState": "loaded", "ActiveState": "active",
                                      "SubState": "waiting", "UnitFileState": "enabled"}
    fake.save()


def install_units() -> None:
    unit_dir().mkdir(parents=True, exist_ok=True)
    (unit_dir() / PATH_UNIT).write_text("[Path]\n", encoding="utf-8")
    (unit_dir() / SERVICE_UNIT).write_text(
        "[Service]\nType=oneshot\nExecStart=/opt/st/bin/session default-model enforce\n", encoding="utf-8")


# --- the units -------------------------------------------------------------------------

def test_the_units_are_unit_systemds_with_the_labels_names(sd):
    """One renderer: the agent's units are `unit systemd`'s two files, named
    after the label, the path unit triggering the label's service."""
    files, _ = dmw.systemd_units(path_unit=PATH_UNIT, service_unit=SERVICE_UNIT)
    assert [name for name, _ in files] == [PATH_UNIT, SERVICE_UNIT]
    path_text, service_text = (text for _, text in files)
    assert f"Unit={SERVICE_UNIT}" in path_text
    assert "WantedBy=default.target" in path_text
    assert all(f"PathChanged={p}" in path_text for p in dmw.watched_paths())
    assert "Type=oneshot" in service_text and "[Install]" not in service_text
    plain, _ = dmw.systemd_units()
    assert [t.replace(PATH_UNIT, "P").replace(SERVICE_UNIT, "S") for _, t in files] == \
        [t.replace(dmw.SYSTEMD_PATH_UNIT, "P").replace(dmw.SYSTEMD_SERVICE_UNIT, "S")
         for _, t in plain]


# --- on ------------------------------------------------------------------------------

def test_on_writes_both_units_enables_the_path_and_runs_the_service_once(sd, capsys):
    path_active(sd)
    rc, out, err = run(["on"], capsys)
    assert rc == dm.OK, out + err
    files, _ = dmw.systemd_units(path_unit=PATH_UNIT, service_unit=SERVICE_UNIT)
    for name, text in files:
        assert (unit_dir() / name).read_text(encoding="utf-8") == text
        assert f"unit   {unit_dir() / name}" in out
    assert changing(sd) == [
        ["--user", "daemon-reload"],
        ["--user", "disable", "--now", PATH_UNIT],
        ["--user", "enable", "--now", PATH_UNIT],
        ["--user", "start", SERVICE_UNIT],
    ]
    n = len(dmw.watched_paths())
    assert f"on     {agent.LABEL}: {PATH_UNIT} active (on demand: runs enforce on each " \
           f"change of its {n} watched paths)" in out
    assert "launchctl" not in out + err and "plist" not in out


def test_on_writes_the_service_file_enabled(sd, capsys):
    path_active(sd)
    run(["on"], capsys)
    rec = json.loads((settings.services_dir() / "default-model.json").read_text(encoding="utf-8"))
    assert rec["label"] == agent.LABEL and rec["enabled"] is True and rec["kind"] == "on-demand"
    assert service_file.check(rec) == []


def test_on_is_exit_4_when_the_path_unit_is_not_active(sd, capsys):
    rc, out, _ = run(["on"], capsys)
    assert rc == dm.FAILED
    assert f"{PATH_UNIT} is not active" in out


def test_on_is_exit_4_when_enable_fails(sd, capsys):
    sd.state["enable_rc"] = 1
    sd.save()
    rc, out, _ = run(["on"], capsys)
    assert rc == dm.FAILED
    assert f"systemd: enable --now {PATH_UNIT} failed (1)" in out
    assert ["--user", "start", SERVICE_UNIT] not in sd.calls()


def test_on_is_exit_4_when_the_first_pass_fails(sd, capsys):
    path_active(sd)
    sd.state["start_rc"] = 1
    sd.save()
    rc, out, _ = run(["on"], capsys)
    assert rc == dm.FAILED
    assert f"systemd: start {SERVICE_UNIT} failed (1)" in out
    assert f"journalctl --user -u {SERVICE_UNIT}" in out


def test_on_dry_run_prints_both_units_and_changes_nothing(sd, capsys):
    rc, out, _ = run(["on", "--dry-run"], capsys)
    assert rc == dm.OK
    assert f"unit   would write {unit_dir() / PATH_UNIT}:" in out
    assert f"unit   would write {unit_dir() / SERVICE_UNIT}:" in out
    assert f"service would write {service_file.path(agent.SERVICE)}:" in out
    assert (f"systemd would: daemon-reload, disable --now {PATH_UNIT}, enable --now "
            f"{PATH_UNIT}, then start {SERVICE_UNIT}") in out
    assert "no systemctl verb that changes anything ran" in out
    assert changing(sd) == []
    assert not unit_dir().exists() and not settings.services_dir().exists()


def test_on_names_a_hand_installed_pair(sd, capsys):
    path_active(sd)
    unit_dir().mkdir(parents=True)
    (unit_dir() / dmw.SYSTEMD_PATH_UNIT).write_text("[Path]\n", encoding="utf-8")
    rc, out, _ = run(["on"], capsys)
    assert rc == dm.OK
    assert f"note   a hand-installed {dmw.SYSTEMD_PATH_UNIT} is there too" in out
    assert f"systemctl --user disable --now {dmw.SYSTEMD_PATH_UNIT}" in out


@pytest.mark.parametrize("dry", [[], ["--dry-run"]])
def test_a_pin_enforce_would_refuse_is_exit_3_with_nothing_written(sd, capsys, dry):
    folder = settings.host_dir(dm.SETTINGS_TOOL)[0]
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "session.json").write_text(json.dumps({"model": {"default": "fable"}}), encoding="utf-8")
    rc, out, err = run(["on", *dry], capsys)
    assert rc == dm.REFUSED and out == ""
    assert err.rstrip().endswith("; nothing was changed")
    assert sd.calls() == [] and not unit_dir().exists()


# --- off ------------------------------------------------------------------------------

def test_off_disables_the_path_removes_both_units_and_writes_the_file(sd, capsys):
    path_active(sd)
    install_units()
    rc, out, err = run(["off"], capsys)
    assert rc == dm.OK, out + err
    assert not (unit_dir() / PATH_UNIT).exists() and not (unit_dir() / SERVICE_UNIT).exists()
    assert changing(sd) == [["--user", "disable", "--now", PATH_UNIT],
                            ["--user", "daemon-reload"]]
    assert f"off    {agent.LABEL} (disabled); units removed: " in out
    rec = json.loads((settings.services_dir() / "default-model.json").read_text(encoding="utf-8"))
    assert rec["enabled"] is False


def test_off_when_nothing_is_there_runs_no_systemctl_verb(sd, capsys):
    rc, out, _ = run(["off"], capsys)
    assert rc == dm.OK
    assert f"off    {agent.LABEL} (was not active)" in out
    assert changing(sd) == []


def test_off_dry_run_changes_nothing(sd, capsys):
    path_active(sd)
    install_units()
    rc, out, _ = run(["off", "--dry-run"], capsys)
    assert rc == dm.OK
    assert f"systemd would: disable --now {PATH_UNIT} (active)" in out
    assert f"unit   would remove {unit_dir() / PATH_UNIT} (present)" in out
    assert changing(sd) == [] and (unit_dir() / PATH_UNIT).exists()


# --- status ---------------------------------------------------------------------------

def test_status_reads_systemd(sd, capsys):
    path_active(sd)
    install_units()
    sd.unit(agent.LABEL, ExecMainCode="1", ExecMainStatus="0", UnitFileState="static")
    rc, out, err = run(["status"], capsys)
    assert rc == dm.OK, out + err
    assert f"unit   {unit_dir() / PATH_UNIT} (present)" in out
    assert "runs   /opt/st/bin/session default-model enforce" in out
    assert "active True" in out and "last exit 0" in out
    assert f"log    journalctl --user -u {SERVICE_UNIT}" in out
    assert "launchctl" not in out + err and "plist" not in out


def test_status_json_when_off(sd, capsys):
    rc, out, _ = run(["status", "--json"], capsys)
    assert rc == dm.OK
    s = json.loads(out)
    assert s["manager"] == "systemd" and s["active"] is False
    assert s["path_unit"] == str(unit_dir() / PATH_UNIT) and s["path_unit_present"] is False
    assert s["service"]["present"] is False


def test_status_with_no_user_bus_is_one_line_exit_4(sd, capsys):
    sd.state["nobus"] = True
    sd.save()
    rc, _, err = run(["status"], capsys)
    assert rc == dm.FAILED
    assert err.startswith(f"{agent.PROG} status: systemd --user cannot be reached")
    assert len(err.strip().splitlines()) == 1


@pytest.mark.parametrize("verb", [["on"], ["off"], ["status"]])
def test_neither_manager_refuses_exit_3(sd, capsys, monkeypatch, verb):
    monkeypatch.setattr(agent, "_systemd", lambda: None)
    rc, out, err = run(verb, capsys)
    assert rc == dm.REFUSED and out == ""
    assert "launchd (macOS) or systemd --user (Linux)" in err
    assert "`session default-model watch`" in err
    assert sd.calls() == []
