"""Access to the local account's Docket state. The parent path must be trusted."""
from contextlib import closing, contextmanager
import fcntl
import os
from pathlib import Path
import sqlite3
import stat


def private_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid()):
        raise ValueError(f"{path}: expected a regular file owned by this user, without links")
    if info.st_mode & 0o077:
        raise ValueError(f"{path}: private file required; restrict its permissions to 600")
    return True


def service_ready(database):
    # Linux flock is independent of SQLite's POSIX record locks. Probe only;
    # a client with a blocked output pipe must never prevent a restart.
    try:
        fcntl.flock(database, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    fcntl.flock(database, fcntl.LOCK_UN)
    return False


def mark_ready(database):
    fcntl.flock(database, fcntl.LOCK_EX)


@contextmanager
def open_state(home: Path, serving):
    if not home.is_absolute():
        raise ValueError("use an absolute path for DOCKET_HOME")
    if serving:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not home.exists():
        raise ValueError(f"no state at {home}; check DOCKET_HOME or start docket serve")

    directory = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError(f"{home}: use a dedicated directory owned by this user with mode 700")
        if serving:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError(f"service already running at {home}") from None
            private_file(home / "config.toml")
        path = home / "docket.db"
        private_file(home / "docket.db-journal")
        # The previous public release used WAL. Even opening its last connection
        # read-write can checkpoint outstanding work. This service uses rollback journals.
        if private_file(home / "docket.db-wal") or private_file(home / "docket.db-shm"):
            raise ValueError("WAL database detected; preserve the files and use a fresh DOCKET_HOME")
        if not private_file(path):
            if not serving:
                raise ValueError(f"no state at {path}; check DOCKET_HOME or start docket serve")
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))

        with path.open("rb") as database:
            # SQLite header bytes 18 and 19 are the write/read versions.
            # WAL persists as version 2 even after a clean shutdown removes sidecars.
            if 2 in database.read(20)[18:20]:
                raise ValueError("WAL database detected; preserve the files and use a fresh DOCKET_HOME")
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                db.row_factory = sqlite3.Row
                tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                if tables and tables not in ({"jobs", "notices"}, {"jobs", "notices", "receivers"}):
                    raise ValueError("earlier Docket database or unknown schema; use a fresh DOCKET_HOME")
                yield db, database
    finally:
        os.close(directory)
