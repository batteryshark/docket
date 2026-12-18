"""One writer for checks and delivery. Clients may add or cancel between steps."""
from datetime import datetime, timezone
import json
from pathlib import Path
import stat
import time


class Offline(Exception):
    """The handler could not connect. No message bytes were sent."""


SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS receivers (
    name TEXT PRIMARY KEY, handler TEXT NOT NULL, address TEXT NOT NULL, is_default INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, created REAL NOT NULL, group_name TEXT NOT NULL, owner TEXT,
    receiver TEXT NOT NULL, destination TEXT NOT NULL,
    session TEXT NOT NULL, purpose TEXT NOT NULL,
    kind TEXT NOT NULL, subject TEXT, interval INTEGER, budget INTEGER NOT NULL,
    notify_expiry INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting', due REAL,
    checks INTEGER NOT NULL DEFAULT 0, observations TEXT NOT NULL DEFAULT '{}',
    seen TEXT NOT NULL DEFAULT '[]', problem TEXT
);
CREATE INDEX IF NOT EXISTS upcoming ON jobs(due) WHERE due IS NOT NULL;
CREATE TABLE IF NOT EXISTS notices (
    id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), step INTEGER NOT NULL,
    created REAL NOT NULL, text TEXT NOT NULL, accepted REAL, receipt TEXT,
    UNIQUE(job, step)
);
COMMIT;
"""


def timestamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def review_closed(path):
    try:
        (path / "CLOSED").stat()
    except FileNotFoundError:
        return False
    return True


def observe(job, seen):
    path = Path(job["subject"])
    try:
        if job["kind"] == "notes":
            if review_closed(path):
                return "closed", None
            names = {p.name for p in path.iterdir()
                     if p.suffix == ".md" and stat.S_ISREG(p.stat().st_mode)}
            new = sorted(names - seen)
            if not new:
                return "no new notes", None
            seen.update(new)
            return "new notes", f"New notes in {path}: {json.dumps(new)}"

        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return "not a regular file", None
        if not info.st_size:
            return "empty", None
        return "present", f"Observed {path} ({info.st_size} bytes). Verify before using."
    except FileNotFoundError:
        return "absent", None
    except OSError as exc:
        return exc.strerror, None


def check(db, job, now):
    step = job["checks"] + 1
    last = step == job["budget"]
    observations = json.loads(job["observations"])
    seen = set(json.loads(job["seen"]))
    state = "ready"
    due = now
    if job["kind"] in ("watch", "notes"):
        outcome, fact = observe(job, seen)
        observations[outcome] = observations.get(outcome, 0) + 1
        if outcome == "closed":
            state, due = "closed", None
        elif fact is None and not last:
            state, due = "waiting", now + job["interval"]
        elif fact is None and not job["notify_expiry"]:
            state, due = "expired", None
        elif fact is None:
            counts = ", ".join(f"{k}: {v}" for k, v in observations.items())
            fact = (f"Stopped checking {job['subject']} after {step} checks "
                    f"(interval {job['interval']}s; {counts}). "
                    "Reconsider the wait; check existing work before retrying.")
        elif job["kind"] == "notes":
            fact += "\nFinal check. Monitoring stopped." if last else f"\nCheck {step}/{job['budget']}."
    elif job["kind"] in ("after", "at", "every"):
        fact = f"Reminder {step}/{job['budget']} due {timestamp(job['due'])}."
    else:
        # A newer CLI can write a condition this running service cannot evaluate.
        problem = f"Unknown schedule {job['kind']!r}. Update the service and recreate this job."
        with db:
            db.execute("UPDATE jobs SET state='unsupported', due=NULL, problem=? "
                       "WHERE id=? AND state='waiting'", (problem, job["id"]))
        return

    # Cancellation may have won while we were looking at the filesystem.
    with db:
        updated = db.execute("""
            UPDATE jobs SET state=?, due=?, checks=?, observations=?, seen=?
            WHERE id=? AND state='waiting'
        """, (state, due, step, json.dumps(observations), json.dumps(sorted(seen)), job["id"]))
        if updated.rowcount and state == "ready":
            text = (f"Docket {job['id']} · {job['group_name']} · {timestamp(now)}\n"
                    f"Commitment: {job['purpose']}\n{fact}")
            db.execute("INSERT INTO notices(id,job,step,created,text) VALUES(?,?,?,?,?)",
                       (f"msg_{job['id']}_{step}", job["id"], step, now, text))


def deliver(db, receivers, job):
    receiver = receivers.get((job["receiver"], job["destination"]))
    if receiver is None:
        # Never fall back to another receiver for a send OR a receipt lookup.
        with db:
            db.execute("UPDATE jobs SET due=NULL, problem=? WHERE id=? AND state=?",
                       (f"Restore receiver {job['receiver']} at {job['destination']} and restart Docket.",
                        job["id"], job["state"]))
        return
    notice = db.execute("SELECT * FROM notices WHERE job=? AND step=?",
                        (job["id"], job["checks"])).fetchone()
    lookup = job["state"] == "checking"
    if not lookup:
        # A review can close while the receiver is offline.
        if job["kind"] == "notes":
            try:
                closed = review_closed(Path(job["subject"]))
            except OSError:
                closed = False  # Still report observed errors on opted-in expiry.
            if closed:
                with db:
                    db.execute("UPDATE jobs SET state='closed', due=NULL, problem=NULL "
                               "WHERE id=? AND state='ready'", (job["id"],))
                return
        # Commit before network I/O. From here on, a crash can mean a lost reply.
        with db:
            if not db.execute("UPDATE jobs SET state='sending', due=NULL, problem=NULL "
                              "WHERE id=? AND state='ready'", (job["id"],)).rowcount:
                return
    try:
        action = receiver.lookup if lookup else receiver.send
        state, detail = action(job["session"], notice)
    except Offline as exc:
        state, detail = ("checking" if lookup else "ready"), f"Offline: {exc}"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        state, detail = "uncertain", f"{type(exc).__name__}: {exc}"

    now = time.time()
    due = now + 10 if state in ("ready", "checking") else None
    if state == "uncertain" and not lookup:
        state, due = "checking", now
    with db:
        if state == "accepted":
            db.execute("UPDATE notices SET accepted=?, receipt=? WHERE id=?",
                       (now, detail, notice["id"]))
            detail = None
            if job["kind"] in ("every", "notes") and job["checks"] < job["budget"]:
                state, due = "waiting", now + job["interval"]
        db.execute("UPDATE jobs SET state=?, due=?, problem=? WHERE id=?",
                   (state, due, detail, job["id"]))


def run(db, receivers):
    with db:
        db.execute("UPDATE jobs SET due=? WHERE state IN ('ready','checking') AND due IS NULL",
                   (time.time(),))
        db.execute("UPDATE jobs SET state='checking', due=?, problem='Interrupted during send' "
                   "WHERE state='sending'", (time.time(),))
    print("Docket running", flush=True)
    while True:
        job = db.execute("SELECT * FROM jobs WHERE due IS NOT NULL ORDER BY due LIMIT 1").fetchone()
        now = time.time()
        if not job or job["due"] > now:
            # Other processes can insert earlier work. No DB writes on idle ticks.
            time.sleep(min(1, job["due"] - now) if job else 1)
        elif job["state"] == "waiting":
            check(db, job, now)
        elif job["state"] in ("ready", "checking"):
            deliver(db, receivers, job)
        else:
            raise ValueError(f"unexpected due state for {job['id']}: {job['state']}; inspect the database")
