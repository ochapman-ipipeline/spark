"""Lightweight console-script entry points.

On native Windows, Python decodes files and subprocess output with the ANSI
code page (e.g. cp1252) unless UTF-8 mode is enabled. Spark reads and writes
UTF-8 text throughout, so the entry points relaunch the interpreter once with
``PYTHONUTF8=1`` before importing the CLI. Child Python processes (gateway,
workers, cron, MCP servers) inherit the variable. This module must stay free of
heavy imports because the parent process only waits for the child.
"""

from __future__ import annotations

import os
import subprocess
import sys


def _should_relaunch() -> bool:
    return (
        sys.platform == "win32"
        and not sys.flags.utf8_mode
        and not getattr(sys, "frozen", False)
        # Respect an explicit user choice, including PYTHONUTF8=0.
        and "PYTHONUTF8" not in os.environ
    )


def ensure_utf8_mode() -> None:
    """Relaunch this exact command in UTF-8 mode on Windows, then exit."""
    if not _should_relaunch():
        return
    import signal

    env = dict(os.environ, PYTHONUTF8="1")
    argv = [sys.executable, *sys.orig_argv[1:]]
    # The child shares this console and receives Ctrl+C/Ctrl+Break itself;
    # the waiting parent must not die first and orphan it.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.SIG_IGN)
    try:
        returncode = subprocess.call(argv, env=env)
    except OSError as exc:
        print(f"spark: could not relaunch in UTF-8 mode ({exc}); continuing", file=sys.stderr)
        return
    sys.exit(returncode)


def spark() -> None:
    ensure_utf8_mode()
    from spark_cli.main import main

    main()


def spark_agent() -> None:
    ensure_utf8_mode()
    from core.run_agent import main

    main()


def spark_acp() -> None:
    ensure_utf8_mode()
    from acp_adapter.entry import main

    main()
