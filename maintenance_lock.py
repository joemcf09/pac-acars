"""Cross-process admission for operations that maintain the same SQLite file."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path


class Busy(RuntimeError):
    pass


def workspace(database):
    database = Path(database).resolve()
    return database.parent / (".maintenance-" + database.name)


@contextmanager
def hold(database, *, service=False, shared=False):
    folder = workspace(database)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder / ("service.lock" if service else "job.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBRLCK if shared else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                raise
            raise Busy("A PAC service still owns this database." if service else
                       "Another database maintenance operation is in progress.") from None
        yield
    finally:
        os.close(fd)
