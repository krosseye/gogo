import errno
import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkstemp

WRITE_TIMEOUT = 0.5
RETRY_INTERVAL = 0.025


class FileBusyError(TimeoutError):
    """Another operation is holding the lock for this resource."""


def _try_lock(descriptor: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _wait_for_retry(deadline: float) -> bool:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    time.sleep(min(RETRY_INTERVAL, remaining))
    return True


@contextmanager
def file_lock(path: Path, *, timeout: float = WRITE_TIMEOUT) -> Iterator[None]:
    """Acquire an exclusive lock for cooperating writers. Timeout is in seconds."""
    lock_path = path.with_name(f"{path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                _try_lock(lock.fileno())
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                if not _wait_for_retry(deadline):
                    raise FileBusyError(
                        f"{path.name} is busy. Try again shortly."
                    ) from error
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def replace_file(source: Path, destination: Path) -> None:
    """Atomically replace a file, allowing Windows readers a moment to close it."""
    deadline = time.monotonic() + WRITE_TIMEOUT
    while True:
        try:
            source.replace(destination)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32) or not _wait_for_retry(
                deadline
            ):
                raise


def write_bytes_atomic(path: Path, data: bytes, *, sync: bool = False) -> None:
    """Publish a complete file using a unique temporary file beside it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            if sync:
                output.flush()
                os.fsync(output.fileno())
        replace_file(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_json_atomic(path: Path, values: object, *, sync: bool = False) -> None:
    write_bytes_atomic(path, json.dumps(values, indent=4).encode("utf-8"), sync=sync)
