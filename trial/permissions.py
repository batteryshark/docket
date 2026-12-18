"""Exercise the real CLI and service with throwaway state and a permissive umask."""
import fcntl
import os
from pathlib import Path
import select
import sqlite3
import stat
import subprocess
import sys


def refused(command, reason):
    result = subprocess.run(command, capture_output=True, text=True, timeout=4)
    assert result.returncode and reason in result.stderr, result.stderr


def replay(started, service):
    os.umask(0)
    home = Path(os.environ["DOCKET_HOME"])
    db = home / "docket.db"
    with started(service, b"Docket running"):
        assert stat.S_IMODE(home.stat().st_mode) == 0o700
        assert stat.S_IMODE(db.stat().st_mode) == 0o600
        refused(service, "already running")
        refused(["docket", "at", "9999-12-31T23:59:59-01:00", "--to", "ses_trial",
                 "--then", "Unprintable UTC time."], "year")
        subprocess.run(["docket", "after", "1d", "--to", "ses_trial", "--then", "x" * 10000],
                       stdout=subprocess.DEVNULL, check=True)

    # Service ownership alone, before publishing the configured receivers.
    directory = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        refused(["docket", "after", "1d", "--to", "ses_trial", "--then", "Too early."], "before arming")
    finally:
        os.close(directory)

    reader = subprocess.Popen(["docket", "list", "--json"], pipesize=4096,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        assert select.select([reader.stdout], [], [], 5)[0] and reader.poll() is None
        with started(service, b"Docket running"):
            assert reader.poll() is None
    finally:
        reader.communicate(timeout=5)

    home.chmod(0o755)
    refused(["docket", "list"], "mode 700")
    home.chmod(0o700)
    db.chmod(0o644)
    refused(service, "private file")
    assert stat.S_IMODE(db.stat().st_mode) == 0o644
    db.chmod(0o600)
    config = home / "config.toml"
    config.touch(mode=0o644)
    refused(["docket", "serve"], "private file")
    config.unlink()

    other = Path("other")
    other.write_text("untouched")
    other.chmod(0o600)
    for path in (config, home / "docket.db-journal"):
        path.symlink_to(other.absolute())
        refused(service, "without links")
        path.unlink()
    db.rename(home / "saved")
    db.hardlink_to(other)
    refused(["docket", "list"], "without links")
    assert other.read_text() == "untouched"
    print("Private state under umask 000. Loose modes, links and a second service refused.")

    db.unlink()
    db.touch(mode=0o600)
    old = sqlite3.connect(db)
    old.execute("CREATE TABLE items (id TEXT)")
    old.close()
    original = db.read_bytes()
    refused(service, "earlier Docket database")
    assert db.read_bytes() == original
    subprocess.run([sys.executable, "-c", """
import os, sqlite3
db = sqlite3.connect('docket/docket.db')
db.execute('PRAGMA journal_mode=WAL')
db.execute("INSERT INTO items VALUES ('pending')")
db.commit()
os._exit(0)
"""], check=True)
    files = {p: p.read_bytes() for p in home.glob("docket.db*")}
    assert home / "docket.db-wal" in files
    refused(service, "WAL database")
    assert all(p.read_bytes() == data for p, data in files.items())
    old = sqlite3.connect(db)
    old.execute("SELECT * FROM items").fetchall()
    old.close()
    assert not (home / "docket.db-wal").exists()
    refused(service, "WAL database")
    print("Earlier databases left intact, with and without WAL sidecars. Blocked reader allowed restart.")
