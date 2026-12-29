"""Console entry points relaunch in UTF-8 mode on native Windows."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from spark_cli import launcher

SRC = str(Path(__file__).resolve().parents[2] / "src")


def test_explicit_pythonutf8_choice_is_never_overridden(monkeypatch):
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setenv("PYTHONUTF8", "0")
    monkeypatch.setattr(launcher.subprocess, "call", lambda *a, **k: pytest.fail("must not relaunch"))
    launcher.ensure_utf8_mode()


@pytest.mark.skipif(sys.platform != "win32", reason="relaunch only happens on Windows")
def test_windows_relaunch_runs_in_utf8_mode_and_propagates_exit_code():
    env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONUTF8"}
    code = (
        f"import sys; sys.path.insert(0, {SRC!r}); "
        "from spark_cli.launcher import ensure_utf8_mode; ensure_utf8_mode(); "
        "import locale; print(sys.flags.utf8_mode, locale.getpreferredencoding(False)); sys.exit(7)"
    )
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 7
    assert result.stdout.split() == ["1", "utf-8"]
