"""Windows gateway service: supervisor, control channel and Task Scheduler backend."""

import asyncio
import os
import subprocess

import pytest

from gateway import control, windows_supervisor
from gateway.restart import GATEWAY_SERVICE_RESTART_EXIT_CODE


def _runner(codes, home=None, stop_after=None):
    calls = []

    def run():
        calls.append(len(calls))
        if stop_after is not None and len(calls) == stop_after:
            (home / windows_supervisor.STOP_MARKER).touch()
        return codes[len(calls) - 1]

    return run, calls


def test_supervisor_restarts_on_restart_code_and_crash_then_exits_on_clean_stop(tmp_path):
    sleeps = []
    run, calls = _runner([GATEWAY_SERVICE_RESTART_EXIT_CODE, 1, 0])

    assert windows_supervisor.supervise(tmp_path, [], sleep=sleeps.append, run=run) == 0
    assert len(calls) == 3
    # Requested restarts are immediate; only the crash backs off.
    assert sleeps == [windows_supervisor._MIN_BACKOFF]
    assert not (tmp_path / windows_supervisor.STATE_FILE).exists()


def test_supervisor_does_not_restart_after_stop_marker(tmp_path):
    run, calls = _runner([1, 1], home=tmp_path, stop_after=1)

    assert windows_supervisor.supervise(tmp_path, [], sleep=lambda _s: pytest.fail("must not back off"), run=run) == 0
    assert len(calls) == 1


def test_supervisor_clears_stale_stop_marker_on_start(tmp_path):
    (tmp_path / windows_supervisor.STOP_MARKER).touch()
    run, calls = _runner([0])

    windows_supervisor.supervise(tmp_path, [], sleep=lambda _s: None, run=run)
    assert calls == [0]


def test_supervisor_backoff_doubles_per_crash_up_to_limit(tmp_path):
    sleeps = []
    run, _calls = _runner([1] * 6 + [0])

    windows_supervisor.supervise(tmp_path, [], sleep=sleeps.append, run=run)

    assert sleeps == [5.0, 10.0, 20.0, 40.0, 60.0, 60.0]


def test_supervisor_cli_passes_profile_args_to_gateway(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(windows_supervisor, "supervise", lambda home, args: seen.update(home=home, args=args) or 0)

    windows_supervisor.main(["--spark-home", str(tmp_path), "--", "--profile", "work"])

    assert seen == {"home": tmp_path, "args": ["--profile", "work"]}
    assert windows_supervisor.gateway_command("python.exe", ["--profile", "work"])[-5:] == [
        "--profile", "work", "gateway", "run", "--replace",
    ]


def test_control_request_is_consumed_only_by_its_target(tmp_path, monkeypatch):
    monkeypatch.setenv("SPARK_HOME", str(tmp_path))
    control.request(control.STOP, os.getpid())

    assert control.take(os.getpid() + 1) is None  # target still alive: left in place
    assert control.take(os.getpid()) == control.STOP
    assert control.take(os.getpid()) is None


def test_control_request_for_dead_process_is_discarded(tmp_path, monkeypatch):
    monkeypatch.setenv("SPARK_HOME", str(tmp_path))
    from gateway import status

    monkeypatch.setattr(status, "_is_process_alive", lambda pid: False)
    control.request(control.RESTART, 424242)

    assert control.take(os.getpid()) is None
    assert not control.control_path().exists()


def test_gateway_control_watcher_dispatches_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("SPARK_HOME", str(tmp_path))
    from gateway.run import _watch_windows_control_requests

    actions = []
    control.request(control.STOP, os.getpid())

    asyncio.run(asyncio.wait_for(
        _watch_windows_control_requests(lambda: actions.append("stop"), lambda: actions.append("restart"), interval=0.01),
        timeout=5,
    ))
    assert actions == ["stop"]


def test_task_xml_runs_supervisor_in_utf8_mode_with_profile(tmp_path, monkeypatch):
    from spark_cli import gateway as gw
    from spark_cli import gateway_windows

    home = tmp_path / "R&D home"
    home.mkdir()
    monkeypatch.setenv("SPARK_HOME", str(home))
    monkeypatch.setattr(gw, "get_python_path", lambda: str(tmp_path / "python.exe"))
    monkeypatch.setattr(gw, "_profile_arg", lambda spark_home=None: "--profile work")

    xml = gateway_windows.generate_task_xml()

    assert "-X utf8 -m gateway.windows_supervisor --spark-home" in xml
    assert "-- --profile work" in xml
    assert "R&amp;D home" in xml
    assert "<LogonTrigger>" in xml
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml


def test_windows_stop_drains_then_forces_and_ends_task(tmp_path, monkeypatch):
    from gateway import status
    from spark_cli import gateway as gw
    from spark_cli import gateway_windows

    monkeypatch.setenv("SPARK_HOME", str(tmp_path))
    monkeypatch.setattr(gw, "_get_restart_drain_timeout", lambda: 0.0)
    monkeypatch.setattr(gateway_windows, "request_graceful_exit", lambda pid, action, timeout: False)
    monkeypatch.setattr(status, "get_running_pid", lambda: 4242)
    killed, schtasks = [], []
    monkeypatch.setattr(status, "terminate_pid", lambda pid, force=False: killed.append((pid, force)))
    monkeypatch.setattr(
        gateway_windows, "_schtasks",
        lambda *args, check=True: schtasks.append(args) or subprocess.CompletedProcess(args, 0),
    )

    gateway_windows.windows_stop(quiet=True)

    assert (tmp_path / windows_supervisor.STOP_MARKER).exists()
    assert killed == [(4242, True)]
    assert schtasks and schtasks[0][0] == "/End"
