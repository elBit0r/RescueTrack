"""Advisory process lock shared by the CLI and the console."""
from contextlib import contextmanager
import os


@contextmanager
def file_lock(path, *, wait=True):
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            import time
            while True:
                stream.seek(0)
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno != 13:
                        raise
                    if not wait:
                        raise BlockingIOError(str(error)) from error
                    time.sleep(0.1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            flags = fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB)
            fcntl.flock(stream, flags)
            yield
