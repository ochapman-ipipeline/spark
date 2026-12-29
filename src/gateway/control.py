"""File-based gateway control requests for platforms without POSIX signals.

On native Windows the gateway cannot receive SIGTERM/SIGUSR1, and
``os.kill`` terminates a process outright. The CLI therefore writes a small
request file that the running gateway polls, which lets ``spark gateway stop``
and ``restart`` drain active sessions exactly as the signal handlers do.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from core.spark_constants import get_spark_home

logger = logging.getLogger(__name__)

STOP = "stop"
RESTART = "restart"
_ACTIONS = frozenset({STOP, RESTART})
_CONTROL_FILE = "gateway.control.json"


def control_path(home: Path | None = None) -> Path:
    return (home or get_spark_home()) / _CONTROL_FILE


def request(action: str, pid: int, home: Path | None = None) -> None:
    """Ask the gateway process *pid* to stop or restart gracefully.

    *home* targets another profile's gateway (defaults to the active one).
    """
    if action not in _ACTIONS:
        raise ValueError(f"Unknown gateway control action: {action}")
    path = control_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"action": action, "pid": int(pid), "requested_at": time.time()}), encoding="utf-8")
    os.replace(tmp, path)


def take(pid: int) -> str | None:
    """Consume a pending request addressed to *pid*, returning its action.

    Requests for other PIDs are left for their owner; stale requests from a
    previous gateway instance are discarded.
    """
    path = control_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.debug("Discarding unreadable gateway control file", exc_info=True)
        _discard(path)
        return None

    action = data.get("action") if isinstance(data, dict) else None
    target = data.get("pid") if isinstance(data, dict) else None
    if target != pid:
        from gateway.status import _is_process_alive

        if not isinstance(target, int) or not _is_process_alive(target):
            _discard(path)
        return None
    _discard(path)
    return action if action in _ACTIONS else None


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        logger.debug("Could not remove gateway control file", exc_info=True)
