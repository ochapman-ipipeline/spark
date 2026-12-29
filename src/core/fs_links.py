"""Directory links that also work on Windows without symlink privileges.

Windows only lets administrators (or Developer Mode) create symbolic links.
Directory junctions need no privilege and behave the same for local folders,
so they are used as a fallback. Python does not report junctions through
``Path.is_symlink()`` before 3.12, so callers that must distinguish a link
from a real directory (e.g. before deleting it) should use
:func:`is_directory_link`.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

_ERROR_PRIVILEGE_NOT_HELD = 1314


def is_directory_link(path: Path) -> bool:
    """Return True for a symlink or a Windows directory junction."""
    if path.is_symlink():
        return True
    if sys.platform != "win32":
        return False
    try:
        return os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except (OSError, AttributeError):
        return False


def link_directory(link: Path, target: Path) -> None:
    """Create *link* pointing at directory *target*.

    Uses a symbolic link, falling back to a junction on Windows when the
    process lacks the symlink privilege.
    """
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        if sys.platform != "win32" or getattr(exc, "winerror", None) != _ERROR_PRIVILEGE_NOT_HELD:
            raise
        import _winapi

        _winapi.CreateJunction(str(Path(target).resolve()), str(link))
