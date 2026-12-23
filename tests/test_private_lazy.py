"""sessiontools._private: sessionplatform's owner-only folders, imported at the call,
so a hook's bare python3 -I without the kit's packages still runs (test_busy)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_importing_a_hook_module_loads_no_sessionplatform():
    code = ("import sys; sys.modules['sessionplatform'] = None; sys.path.insert(0, sys.argv[1]); "
            "import sessiontools.busy, sessiontools.settings, sessiontools.settle; print('ok')")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT / "src")],
                         capture_output=True, text=True, timeout=60, check=False)
    assert out.stdout.strip() == "ok", out.stderr


@pytest.mark.skipif(os.name == "nt", reason="the 0700 fallback is POSIX's")
def test_without_sessionplatform_make_is_mkdir_0700(tmp_path):
    target = tmp_path / "a" / "b"
    code = ("import sys; sys.modules['sessionplatform'] = None; sys.path.insert(0, sys.argv[1]); "
            "from sessiontools import _private; _private.make(sys.argv[2], parents=True); "
            "_private.make(sys.argv[2], exist_ok=True); _private.mkdir(sys.argv[3])")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT / "src"), str(target),
                          str(tmp_path / "c")], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "c").stat().st_mode) == 0o700


def test_with_sessionplatform_make_goes_through_it(monkeypatch, tmp_path):
    from sessionplatform import private
    seen = []
    monkeypatch.setattr(private, "make", lambda p, parents=False, exist_ok=False: seen.append((str(p), parents, exist_ok)))
    from sessiontools import _private
    _private.make(tmp_path / "x", parents=True, exist_ok=True)
    assert seen == [(str(tmp_path / "x"), True, True)]
