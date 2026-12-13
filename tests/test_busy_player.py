"""The busy/stop sound's player, by platform (`busy.default_player`,
`busy.player_argv`, the `player` key).

No real player runs here: every PATH is a tmp dir of fakes that log their
argv, and the conftest puts silent stand-ins for paplay, pw-play and aplay
first on the process PATH.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sessiontools import busy

ROOT = Path(__file__).resolve().parent.parent
LINUX = ("paplay", "pw-play", "aplay")


def bin_with(tmp_path: Path, *names: str) -> str:
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    for name in names:
        path = folder / name
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)
    return str(folder)


# --- default_player -----------------------------------------------------------------------


def test_macos_is_afplay_without_a_lookup(tmp_path):
    assert busy.default_player({"PATH": str(tmp_path)}, "darwin") == busy.AFPLAY


@pytest.mark.parametrize(("present", "want"), [
    (LINUX, "paplay"),
    (("pw-play", "aplay"), "pw-play"),
    (("aplay",), "aplay"),
    (("aplay", "paplay"), "paplay"),
])
def test_linux_is_the_first_of_paplay_pw_play_aplay_on_path(tmp_path, present, want):
    assert busy.default_player({"PATH": bin_with(tmp_path, *present)}, "linux") == want


def test_linux_with_no_player_is_none(tmp_path):
    assert busy.default_player({"PATH": bin_with(tmp_path, "afplay")}, "linux") is None


def test_a_non_executable_player_is_not_found(tmp_path):
    folder = bin_with(tmp_path, "paplay")
    (Path(folder) / "paplay").chmod(0o644)
    assert busy.default_player({"PATH": folder}, "linux") is None


def test_the_platform_is_read_when_called(monkeypatch, tmp_path):
    env = {"PATH": bin_with(tmp_path, "aplay")}
    monkeypatch.setattr(busy, "_platform", lambda: "darwin")
    assert busy.default_player(env) == busy.AFPLAY
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    assert busy.default_player(env) == "aplay"


# --- player_argv --------------------------------------------------------------------------


def sound(player: str) -> busy.Sound:
    return busy.Sound(file=Path("/x.wav"), delay=0.0, auto_arm=True, player=player)


@pytest.mark.parametrize("player", ["afplay", "paplay", "pw-play", "aplay"])
def test_a_command_player_is_its_own_argv(player, tmp_path):
    assert busy.player_argv(sound(player), {"PATH": str(tmp_path)}) == (player,)


def test_engine_falls_back_to_the_platform_player(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    env = {"PATH": bin_with(tmp_path, "pw-play")}
    assert busy.player_argv(sound(busy.ENGINE), env) == ("pw-play",)


def test_no_sound_and_no_player_is_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    assert busy.player_argv(None, {"PATH": str(tmp_path)}) == ()


# --- the `player` key ---------------------------------------------------------------------


def block(wav: Path, **extra) -> dict:
    data = {"enabled": True, "busy": {"file": str(wav), "delay": 2, "auto_arm": True}}
    data["busy"].update(extra)
    return data


@pytest.fixture
def wav(tmp_path) -> Path:
    path = tmp_path / "s.wav"
    path.write_text("RIFF", encoding="utf-8")
    return path


def test_unset_on_linux_is_paplay_when_present(monkeypatch, tmp_path, wav):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    got = busy._valid(block(wav), {"PATH": bin_with(tmp_path, *LINUX), "HOME": str(tmp_path)})
    assert got is not None and got.player == "paplay"


def test_unset_on_linux_with_no_player_is_silent(monkeypatch, tmp_path, wav):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    assert busy._valid(block(wav), {"PATH": bin_with(tmp_path), "HOME": str(tmp_path)}) is None


def test_unset_on_macos_is_afplay_unchanged(monkeypatch, tmp_path, wav):
    monkeypatch.setattr(busy, "_platform", lambda: "darwin")
    got = busy._valid(block(wav), {"PATH": bin_with(tmp_path), "HOME": str(tmp_path)})
    assert got is not None and got.player == busy.AFPLAY


@pytest.mark.parametrize("player", ["paplay", "pw-play", "aplay", "afplay", "engine"])
def test_each_named_player_is_accepted(monkeypatch, tmp_path, wav, player):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    got = busy._valid(block(wav, player=player), {"PATH": str(tmp_path), "HOME": str(tmp_path)})
    assert got is not None and got.player == player


@pytest.mark.parametrize("player", ["PAPLAY", "pwplay", "", None, 1])
def test_any_other_player_is_silent(tmp_path, wav, player):
    env = {"PATH": bin_with(tmp_path, *LINUX), "HOME": str(tmp_path)}
    assert busy._valid(block(wav, player=player), env) is None


def test_the_schema_allows_exactly_players():
    schema = json.loads((ROOT / "settings" / "sounds.schema.json").read_text(encoding="utf-8"))
    enum = schema["properties"]["busy"]["properties"]["player"]["enum"]
    assert set(enum) == busy.PLAYERS
    assert set(LINUX) <= set(enum)


# --- the seams play nothing without a player ----------------------------------------------


def fake_subprocess(popen):
    """`busy`'s view of subprocess, with POPEN: the real module stays whole
    for every other fixture's teardown."""
    import subprocess
    from types import SimpleNamespace
    return SimpleNamespace(Popen=popen, DEVNULL=subprocess.DEVNULL,
                           TimeoutExpired=subprocess.TimeoutExpired)


def test_play_with_no_player_arms_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    slot = tmp_path / "s" / "sounds" / "busy"
    slot.parent.parent.mkdir()
    assert busy.play(slot, tmp_path / "x.wav") is None
    assert not (slot / busy.TOKEN).exists()


def test_play_on_linux_spawns_the_waiter_with_the_found_player(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    monkeypatch.setenv("PATH", bin_with(tmp_path, "pw-play", "aplay"))
    seen = []

    class Waiter:
        pid = 4242

    def popen(argv, **kwargs):
        seen.append(list(argv))
        return Waiter()

    monkeypatch.setattr(busy, "subprocess", fake_subprocess(popen))
    slot = tmp_path / "s" / "sounds" / "busy"
    slot.parent.parent.mkdir()
    assert busy.play(slot, tmp_path / "x.wav", 1.0) is not None
    [argv] = seen
    assert argv[-1] == "pw-play"


def test_wait_with_no_player_plays_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(busy, "subprocess", fake_subprocess(
        lambda *a, **k: pytest.fail("a player was started")))
    assert busy.wait(tmp_path, "tok", 0.0, tmp_path / "x.wav") == 0


def test_stop_run_with_no_player_and_no_mouth_plays_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(busy, "_quiet_run", lambda *a, **k: pytest.fail("ran something"))
    assert busy.stop_run(tmp_path / "x.wav", (str(tmp_path / "no-mouth"),)) == ""


def test_stop_run_on_linux_falls_back_to_the_found_player(monkeypatch, tmp_path):
    monkeypatch.setattr(busy, "_platform", lambda: "linux")
    monkeypatch.setenv("PATH", bin_with(tmp_path, "aplay"))
    ran = []
    monkeypatch.setattr(busy, "_quiet_run", lambda argv, timeout=None: ran.append(argv) or 0)
    file = tmp_path / "x.wav"
    assert busy.stop_run(file, (str(tmp_path / "no-mouth"),)) == "player"
    assert ran == [["aplay", str(file)]]
