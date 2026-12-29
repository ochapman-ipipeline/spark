"""Keep the Spark gateway running under the Windows Task Scheduler.

Task Scheduler cannot restart a task based on its exit code, so the scheduled
task runs this supervisor (under ``pythonw.exe``) which mirrors the systemd and
launchd service contract:

* exit 0                                   -> stopped on request, supervisor exits
* exit ``GATEWAY_SERVICE_RESTART_EXIT_CODE`` -> restart immediately
* any other exit                           -> restart with back-off

The gateway runs under the console interpreter with a hidden console so its
own child processes (PowerShell tool commands, MCP servers) do not flash
windows. ``spark gateway stop`` drops a stop marker before asking the gateway
to drain, so an exit during shutdown is never treated as a crash.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
STOP_MARKER = "gateway.supervisor.stop"
STATE_FILE = "gateway.supervisor.json"
LOG_FILE = "gateway.service.log"
_MIN_BACKOFF = 5.0
_MAX_BACKOFF = 60.0
_HEALTHY_RUN = 60.0


def console_python(executable: str) -> str:
    """Return the console interpreter next to a (possibly windowless) one."""
    path = Path(executable)
    if path.name.lower() == "pythonw.exe":
        candidate = path.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return executable


def windowless_python(executable: str) -> str:
    path = Path(executable)
    if path.name.lower() == "python.exe":
        candidate = path.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return executable


def gateway_command(python: str, profile_args: list[str]) -> list[str]:
    return [python, "-X", "utf8", "-m", "spark_cli.main", *profile_args, "gateway", "run", "--replace"]


def _write_state(home: Path, child_pid: int | None) -> None:
    payload = {"pid": os.getpid(), "child_pid": child_pid, "updated_at": time.time()}
    tmp = home / (STATE_FILE + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, home / STATE_FILE)


def read_state(home: Path) -> dict | None:
    try:
        data = json.loads((home / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def supervise(home: Path, profile_args: list[str], *, sleep=time.sleep, run=None) -> int:
    from gateway.restart import GATEWAY_SERVICE_RESTART_EXIT_CODE

    stop_marker = home / STOP_MARKER
    stop_marker.unlink(missing_ok=True)
    (home / "logs").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, SPARK_HOME=str(home), PYTHONUTF8="1")
    cmd = gateway_command(console_python(sys.executable), profile_args)
    backoff = _MIN_BACKOFF

    def _default_run() -> int:
        with open(home / "logs" / LOG_FILE, "ab") as log:
            proc = subprocess.Popen(
                cmd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
            _write_state(home, proc.pid)
            return proc.wait()

    run = run or _default_run
    try:
        while True:
            started = time.monotonic()
            returncode = run()
            ran_for = time.monotonic() - started
            _write_state(home, None)
            if stop_marker.exists():
                return 0
            if returncode == 0:
                return 0
            if returncode == GATEWAY_SERVICE_RESTART_EXIT_CODE:
                backoff = _MIN_BACKOFF
                continue
            if ran_for >= _HEALTHY_RUN:
                backoff = _MIN_BACKOFF
            sleep(backoff)
            backoff = min(_MAX_BACKOFF, backoff * 2)
            if stop_marker.exists():
                return 0
    finally:
        (home / STATE_FILE).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gateway.windows_supervisor")
    parser.add_argument("--spark-home", required=True)
    parser.add_argument("profile_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    profile_args = [a for a in args.profile_args if a != "--"]
    return supervise(Path(args.spark_home), profile_args)


if __name__ == "__main__":
    sys.exit(main())
