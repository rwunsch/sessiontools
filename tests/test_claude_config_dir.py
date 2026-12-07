"""Every reader of Claude Code's own directory follows CLAUDE_CONFIG_DIR.

A separate profile (`CLAUDE_CONFIG_DIR=~/.claude-x claude`) keeps its live
sidecars in `$CLAUDE_CONFIG_DIR/sessions` and its transcripts in
`$CLAUDE_CONFIG_DIR/projects`. Read from `~/.claude` instead, `session list`
misses the session and seat mail never reaches it (measured on Linux,
2026-12-07: a seat named by name stayed asleep)."""
from __future__ import annotations

import json
from pathlib import Path

from sessiontools import claude_code, window
from sessiontools.start import resume


def test_config_dir_defaults_to_home_dot_claude(tmp_path):
    env = {"HOME": str(tmp_path)}
    assert claude_code.config_dir(env) == tmp_path / ".claude"


def test_config_dir_follows_claude_config_dir(tmp_path):
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / "prof")}
    assert claude_code.config_dir(env) == tmp_path / "prof"


def test_empty_claude_config_dir_is_unset(tmp_path):
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": ""}
    assert claude_code.config_dir(env) == tmp_path / ".claude"


def test_config_dir_expands_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": "~/prof"}
    assert claude_code.config_dir(env) == tmp_path / "prof"


def test_sidecars_follow_the_profile(tmp_path):
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / "prof")}
    assert claude_code.sidecar_dir(env) == tmp_path / "prof" / "sessions"


def test_sidecar_override_still_wins(tmp_path):
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / "prof"),
           "SESSION_SIDECAR_DIR": str(tmp_path / "side")}
    assert claude_code.sidecar_dir(env) == tmp_path / "side"


def test_projects_follow_the_profile(tmp_path):
    env = {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / "prof")}
    assert window.projects_dir(env) == tmp_path / "prof" / "projects"


def test_projects_override_still_wins_even_empty(tmp_path):
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "prof"), "CLAUDE_PROJECTS_DIR": ""}
    assert window.projects_dir(env) == Path("")


def test_resume_reads_the_profiles_transcript(tmp_path, monkeypatch):
    prof = tmp_path / "prof"
    sid = "11111111-2222-3333-4444-555555555555"
    rec = prof / "projects" / "-w" / f"{sid}.jsonl"
    rec.parent.mkdir(parents=True)
    rec.write_text(json.dumps({"cwd": "/work/here"}) + "\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(prof))
    assert resume.recover_resume_cwd(sid) == "/work/here"


def test_resume_with_explicit_home_ignores_the_profile(tmp_path, monkeypatch):
    sid = "11111111-2222-3333-4444-555555555555"
    rec = tmp_path / ".claude" / "projects" / "-w" / f"{sid}.jsonl"
    rec.parent.mkdir(parents=True)
    rec.write_text(json.dumps({"cwd": "/from/home"}) + "\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "elsewhere"))
    assert resume.recover_resume_cwd(sid, home=str(tmp_path)) == "/from/home"
