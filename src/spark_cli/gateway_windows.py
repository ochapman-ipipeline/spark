"""Windows gateway service management through the Task Scheduler.

The scheduled task starts at user logon and runs ``gateway.windows_supervisor``
under ``pythonw.exe``; the supervisor restarts the gateway after a requested
restart or a crash (see that module). Stop and restart requests are delivered
through ``gateway.control`` so active sessions drain gracefully.

No elevation is required: the task runs as the current user with an
interactive token, like a systemd user unit or a launchd agent.
"""

from __future__ import annotations

import getpass
import os
import subprocess
import time
from pathlib import Path
from xml.sax.saxutils import escape

TASK_FOLDER = "\\Spark\\"
TASK_XML_FILE = "gateway-task.xml"
_SCHTASKS = "schtasks"


def _gw():
    from spark_cli import gateway

    return gateway


def get_task_name() -> str:
    return TASK_FOLDER + _gw().get_service_name()


def _home() -> Path:
    from core.spark_constants import get_spark_home

    return get_spark_home()


def _task_xml_path() -> Path:
    return _home() / TASK_XML_FILE


def _current_user() -> str:
    user = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{user}" if domain else user


def generate_task_xml() -> str:
    from gateway.windows_supervisor import windowless_python

    gw = _gw()
    spark_home = str(_home().resolve())
    python = windowless_python(gw.get_python_path())
    args = ["-X", "utf8", "-m", "gateway.windows_supervisor", "--spark-home", spark_home]
    profile_arg = gw._profile_arg(spark_home)
    if profile_arg:
        args += ["--", *profile_arg.split()]
    arguments = subprocess.list2cmdline(args)
    user = escape(_current_user())

    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Spark messaging gateway ({escape(spark_home)})</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(python)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(gw.PROJECT_ROOT))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _schtasks(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [_SCHTASKS, *args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, result.args, output=result.stdout, stderr=result.stderr
        )
    return result


def task_installed() -> bool:
    try:
        return _schtasks("/Query", "/TN", get_task_name(), check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def task_definition_is_current() -> bool:
    try:
        return _task_xml_path().read_text(encoding="utf-16") == generate_task_xml()
    except OSError:
        return False


def _register_task() -> None:
    xml_path = _task_xml_path()
    xml_path.parent.mkdir(parents=True, exist_ok=True)
    xml_path.write_text(generate_task_xml(), encoding="utf-16")
    _schtasks("/Create", "/TN", get_task_name(), "/XML", str(xml_path), "/F")


def _supervisor_pids() -> tuple[int | None, int | None]:
    """Return (supervisor_pid, gateway_pid) when the supervisor is alive."""
    from gateway.status import _is_process_alive
    from gateway.windows_supervisor import read_state

    state = read_state(_home())
    if not state:
        return None, None
    pid = state.get("pid")
    if not isinstance(pid, int) or not _is_process_alive(pid):
        return None, None
    child = state.get("child_pid")
    return pid, child if isinstance(child, int) and _is_process_alive(child) else None


def service_pids() -> set[int]:
    """Gateway PIDs owned by the scheduled-task supervisor."""
    _supervisor, child = _supervisor_pids()
    return {child} if child else set()


def stop_all_supervisors() -> int:
    """Terminate every profile's gateway supervisor so killed gateways stay down."""
    from gateway.status import normalize_cmdline, terminate_pid, windows_process_table

    stopped = 0
    for pid, _parent, command in windows_process_table():
        if pid != os.getpid() and "-m gateway.windows_supervisor" in normalize_cmdline(command):
            try:
                terminate_pid(pid, force=True)
                stopped += 1
            except (ProcessLookupError, PermissionError, OSError):
                pass
    return stopped


def request_graceful_exit(pid: int, action: str, timeout: float) -> bool:
    """Ask *pid* to stop/restart via the control file; True once it exits."""
    from gateway import control
    from gateway.status import _is_process_alive

    control.request(action, pid)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_process_alive(pid):
            return True
        time.sleep(0.3)
    return not _is_process_alive(pid)


def _write_stop_marker() -> None:
    from gateway.windows_supervisor import STOP_MARKER

    home = _home()
    home.mkdir(parents=True, exist_ok=True)
    (home / STOP_MARKER).touch()


def windows_install(force: bool = False) -> None:
    from core.spark_constants import display_spark_home

    name = get_task_name()
    if task_installed() and not force:
        if not task_definition_is_current():
            print(f"↻ Repairing outdated scheduled task: {name}")
            _register_task()
            print("✓ Service definition updated")
            return
        print(f"Service already installed as scheduled task: {name}")
        print("Use --force to reinstall")
        return

    print(f"Installing scheduled task: {name}")
    _register_task()
    print()
    print("✓ Service installed (starts automatically when you sign in)")
    print()
    print("Next steps:")
    print("  spark gateway start              # Start now")
    print("  spark gateway status             # Check status")
    print(f"  Get-Content {display_spark_home()}\\logs\\gateway.log -Wait  # View logs")


def windows_uninstall() -> None:
    if task_installed():
        windows_stop(quiet=True)
        _schtasks("/Delete", "/TN", get_task_name(), "/F")
    _task_xml_path().unlink(missing_ok=True)
    print("✓ Service uninstalled")


def windows_start() -> None:
    from gateway.windows_supervisor import STOP_MARKER

    if not task_installed():
        print("↻ Scheduled task missing; registering service definition")
        _register_task()
    elif not task_definition_is_current():
        print("↻ Updated gateway scheduled task to match the current Spark install")
        _register_task()
    (_home() / STOP_MARKER).unlink(missing_ok=True)
    _schtasks("/Run", "/TN", get_task_name())
    print("✓ Service started")


def windows_stop(quiet: bool = False) -> None:
    from gateway import control
    from gateway.status import get_running_pid, terminate_pid

    _write_stop_marker()
    pid = get_running_pid()
    if pid is not None:
        drain = max(10.0, _gw()._get_restart_drain_timeout())
        if not request_graceful_exit(pid, control.STOP, timeout=drain):
            try:
                terminate_pid(pid, force=True)
                print(f"⚠ Gateway PID {pid} did not exit gracefully; terminated")
            except (ProcessLookupError, PermissionError, OSError):
                pass
    _schtasks("/End", "/TN", get_task_name(), check=False)
    if not quiet:
        print("✓ Service stopped")


def windows_restart() -> None:
    from gateway import control
    from gateway.status import get_running_pid

    pid = get_running_pid()
    supervisor, _child = _supervisor_pids()
    if pid is not None and supervisor is not None:
        control.request(control.RESTART, pid)
        print("✓ Service restart requested")
        return
    if pid is not None:
        # Running in the foreground elsewhere; hand it over to the service.
        drain = max(10.0, _gw()._get_restart_drain_timeout())
        request_graceful_exit(pid, control.STOP, timeout=drain)
    windows_start()


def windows_status(deep: bool = False) -> None:
    from gateway.status import get_running_pid

    name = get_task_name()
    print(f"Scheduled task: {name}")
    if task_definition_is_current():
        print("✓ Service definition matches the current Spark install")
    else:
        print("⚠ Service definition is stale relative to the current Spark install")
        print("  Run: spark gateway start")

    supervisor, _child = _supervisor_pids()
    pid = get_running_pid()
    if supervisor is not None and pid is not None:
        print(f"✓ Gateway service is running (PID: {pid}, supervisor PID: {supervisor})")
    elif supervisor is not None:
        print(f"⚠ Gateway supervisor is running (PID: {supervisor}) but the gateway is not up yet")
    elif pid is not None:
        print(f"⚠ Gateway is running outside the service (PID: {pid})")
    else:
        print("✗ Gateway service is not running")
        print("  Run: spark gateway start")

    for line in _gw()._runtime_health_lines() or []:
        print(f"  {line}")

    if deep:
        from gateway.windows_supervisor import LOG_FILE

        for log_name in (LOG_FILE, "gateway.log"):
            log_file = _home() / "logs" / log_name
            if log_file.exists():
                print()
                print(f"Recent {log_name}:")
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                for line in lines[-20:]:
                    print(f"  {line}")
