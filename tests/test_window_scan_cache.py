"""The scan cache: a transcript is read whole once, then only what was
appended. Whatever the cache holds, `scan(path, cache_dir)` gives what
`scan(path)` gives."""

from __future__ import annotations

import json
import os

from sessiontools import window


def row(used: int, model: str = "claude-opus-4-1", ts: str = "2026-12-28T10:00:00Z") -> str:
    return json.dumps({"timestamp": ts, "message": {"model": model, "usage": {
        "input_tokens": used, "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0}}}) + "\n"


def same(path, cache):
    assert window.scan(path, cache_dir=cache) == window.scan(path)
    return window.scan(path, cache_dir=cache)


def test_an_appended_transcript_reads_only_the_new_bytes(tmp_path, monkeypatch):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    t.write_text(row(100) + row(300) + row(200))
    assert same(t, cache).used == 200
    fed = []
    real = window._Fold.feed
    monkeypatch.setattr(window._Fold, "feed", lambda self, line: (fed.append(line), real(self, line)))
    with t.open("a") as f:
        f.write(row(250, ts="2026-12-28T11:00:00Z"))
    u = window.scan(t, cache_dir=cache)
    assert (u.used, u.peak, u.usage_rows, u.last_request_at) == (250, 300, 4, "2026-12-28T11:00:00.000Z")
    assert len(fed) == 1                       # only the appended row was read
    monkeypatch.undo()
    assert u == window.scan(t)


def test_a_half_written_tail_counts_now_and_is_read_again_later(tmp_path):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    t.write_text(row(100) + row(400)[:-1])      # the last row has no newline yet
    assert same(t, cache).used == 400
    with t.open("a") as f:
        f.write("\n" + row(150))
    assert same(t, cache).used == 150
    assert same(t, cache).usage_rows == 3


def test_a_line_cut_mid_write_is_finished_later(tmp_path):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    whole = row(500)
    t.write_text(row(100) + whole[:20])
    assert same(t, cache).used == 100
    with t.open("a") as f:
        f.write(whole[20:])
    assert same(t, cache).used == 500


def test_a_rewritten_transcript_is_read_whole(tmp_path):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    t.write_text(row(100) + row(900))
    same(t, cache)
    t.write_text(row(7) + row(8) + row(9))     # same inode, other bytes, longer
    assert same(t, cache).peak == 9


def test_a_truncated_or_replaced_transcript_is_read_whole(tmp_path):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    t.write_text(row(100) + row(900) + row(800))
    same(t, cache)
    t.write_text(row(5))                         # shorter
    assert same(t, cache).used == 5
    new = tmp_path / "new.jsonl"
    new.write_text(row(5) + row(6) + row(7) + row(8))
    os.replace(new, t)                           # another inode
    assert same(t, cache).usage_rows == 4


def test_a_broken_cache_is_never_an_error(tmp_path):
    t, cache = tmp_path / "s.jsonl", tmp_path / "cache"
    t.write_text(row(100) + row(200))
    same(t, cache)
    for f in cache.iterdir():
        f.write_text("{not json")
    assert same(t, cache).used == 200
    unwritable = tmp_path / "file-not-dir"
    unwritable.write_text("x")
    assert window.scan(t, cache_dir=unwritable) == window.scan(t)


def test_of_keeps_its_cache_in_the_state_dir_unless_turned_off(tmp_path):
    proj = tmp_path / "projects" / "-x"
    proj.mkdir(parents=True)
    (proj / "sid.jsonl").write_text(row(1000))
    state = tmp_path / "state"
    env = {"CLAUDE_PROJECTS_DIR": str(tmp_path / "projects"), "SESSION_STATE_DIR": str(state),
           "HOME": str(tmp_path)}
    assert window.of("sid", "/x", env).used == 1000
    assert list((state / "window").glob("*.json"))
    off = {**env, "SESSION_STATE_DIR": str(tmp_path / "state2"), window.SCAN_CACHE_ENV: "0"}
    assert window.of("sid", "/x", off).used == 1000
    assert not (tmp_path / "state2" / "window").exists()
