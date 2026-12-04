"""Non-blocking, cross-process exclusive locks on a file.

``fcntl.flock`` on POSIX, ``msvcrt.locking`` on Windows. A lock belongs to one
open handle: another handle on the same file, in this process or any other,
cannot take it until the holder unlocks or closes it. The OS drops the lock
when the holding process exits, however it exits, so a crash never leaves a
stale lock behind.
"""

from __future__ import annotations

import errno
import os
import sys
from pathlib import Path
from typing import TextIO

# How a held lock is reported: BlockingIOError (EAGAIN/EWOULDBLOCK) by flock,
# EACCES or EDEADLOCK by msvcrt.
_HELD_ERRNOS = frozenset({errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK})


def lock_nowait(handle: TextIO) -> None:
    """Lock *handle*'s file exclusively without waiting; OSError if that fails."""
    if sys.platform == "win32":
        import msvcrt

        # msvcrt locks a byte range: give the file its one byte, once (the
        # handle appends, so writing on every lock would grow the file).
        if os.fstat(handle.fileno()).st_size == 0:
            handle.write("0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(handle: TextIO) -> None:
    """Release a lock taken by :func:`lock_nowait` (the handle stays open)."""
    if sys.platform == "win32":
        import msvcrt

        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def try_lock(path: Path) -> TextIO | None:
    """Open *path* (creating it) and lock it exclusively without waiting.

    Returns the open handle, which holds the lock until :func:`release`, or
    ``None`` when another handle holds it. Any other failure is raised.
    """
    handle = path.open("a+")
    try:
        lock_nowait(handle)
    except OSError as exc:
        handle.close()
        if isinstance(exc, BlockingIOError) or exc.errno in _HELD_ERRNOS:
            return None
        raise
    return handle


def release(handle: TextIO) -> None:
    """Unlock and close a handle returned by :func:`try_lock`."""
    try:
        unlock(handle)
    finally:
        handle.close()
