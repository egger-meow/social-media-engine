"""Cooperative per-file locks on local filesystems."""
from contextlib import contextmanager
import os
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            stream.seek(0)
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except PermissionError:
                    time.sleep(0.1)
        else:
            fcntl.flock(stream, fcntl.LOCK_EX)
        # Closing this descriptor releases its lock, including on errors.
        yield
