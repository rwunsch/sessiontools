"""`session sound engine` off macOS: the engine is Swift and AVAudioEngine, so
`build` and `on` refuse in one line, exit 2, and `status` and `off` work
without launchctl (tests/test_sound_service.py covers macOS and skips here).
"""

from __future__ import annotations

import json

import pytest

from sessiontools import cli, settings
from sessiontools.sound import service


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(service, "_macos", lambda: False)

    def no_launchctl(*a):
        pytest.fail(f"launchctl ran off macOS: {a}")

    monkeypatch.setattr(service, "_launchctl", no_launchctl)
    monkeypatch.setattr(service, "ping", lambda port=None, timeout=0, env=None: None)


def run(argv, capsys) -> tuple[int, str, str]:
    rc = cli.main(["sound", "engine", *argv])
    out = capsys.readouterr()
    return rc, out.out, out.err


@pytest.mark.parametrize("verb", [["build"], ["build", "--force"], ["on"], ["on", "--dry-run"]])
def test_build_and_on_refuse_in_one_line_exit_2(linux, capsys, verb):
    rc, out, err = run(verb, capsys)
    assert rc == 2 and out == ""
    assert err == f"{service.PROG} {verb[0]}: refused: the sound engine is macOS only " \
                  "(AVAudioEngine)\n"
    assert not service.bin_dir().exists()


def test_status_reports_without_launchctl(linux, capsys):
    rc, out, err = run(["status"], capsys)
    assert rc == 0, err
    assert "loaded False" in out
    assert "macOS only (AVAudioEngine): nothing loads on this host" in out
    assert "legacy" not in out


def test_status_json(linux, capsys):
    rc, out, _ = run(["status", "--json"], capsys)
    assert rc == 0
    s = json.loads(out)
    assert s["loaded"] is False and s["pid"] is None and s["legacy"]["stale"] is False


@pytest.mark.parametrize("verb", [["off"], ["off", "--dry-run"], ["off", "--purge"]])
def test_off_says_nothing_is_loaded_and_changes_nothing(linux, capsys, verb):
    rc, out, err = run(verb, capsys)
    assert rc == 0, err
    assert out == ("off    the sound engine is macOS only (AVAudioEngine): nothing is loaded "
                   "on this host; nothing was changed\n")
    assert not settings.services_dir().exists()
