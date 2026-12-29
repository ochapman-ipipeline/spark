"""Non-destructive process liveness checks.

``os.kill(pid, 0)`` is the POSIX idiom for "does this PID exist?", but on
Windows any signal other than CTRL_C/CTRL_BREAK calls ``TerminateProcess``:
the probe kills the process it was meant to inspect. Use :func:`pid_exists`
instead wherever a PID is only being checked.
"""

from __future__ import annotations

import os
import sys

_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def pid_exists(pid: int, *, denied_is_alive: bool = True) -> bool:
    """Return True when *pid* refers to a running process.

    *denied_is_alive* decides how a process we may not inspect is reported
    (POSIX ``PermissionError`` / Windows access denied), so call sites can
    keep their existing semantics.
    """
    if not pid or pid < 0:
        return False
    if sys.platform == "win32":
        return _windows_pid_exists(pid, denied_is_alive)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return denied_is_alive
    except OSError:
        return False
    return True


def _windows_pid_exists(pid: int, denied_is_alive: bool) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return denied_is_alive if ctypes.get_last_error() == _ERROR_ACCESS_DENIED else False
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return False
        return exit_code.value == _STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)
