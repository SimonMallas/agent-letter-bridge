"""Safe observations and cmux placement for starting a resident bridge."""
import errno
import fcntl
import os
from pathlib import Path
import stat


def lock_state(root):
    """Return free, held, or unknown without changing the Bridge lock.

    A held lock, not a heartbeat or recorded PID, forbids another poller.
    Unreadable or unsafe lock paths are unknown and must never authorize one.
    """
    path = Path(root) / 'bridge.lock'
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError:
        return 'free' if Path(root).is_dir() else 'unknown'
    except OSError:
        return 'unknown'
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return 'unknown'
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            return 'held' if exc.errno in (errno.EAGAIN, errno.EACCES) else 'unknown'
        fcntl.flock(fd, fcntl.LOCK_UN)
        return 'free'
    finally:
        os.close(fd)
