"""Local Linux workers sharing a persistent filesystem."""
from contextlib import contextmanager
import fcntl


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield
