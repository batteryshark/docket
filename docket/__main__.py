import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

from . import receivers, schedule
from .state import mark_ready, open_state, service_ready


CANCELLABLE = ("waiting", "ready", "unsupported")


def emit(**result):
    print(json.dumps({"schema_version": 1, **result}, allow_nan=False))


def duration(text):
    match = re.fullmatch(r"([1-9]\d{0,7})([smhd])", text)
    if not match:
        raise argparse.ArgumentTypeError("use a positive duration like 30s, 20m, 2h or 1d")
    seconds = int(match[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[match[2]]
    if seconds > 365 * 86400:
        raise argparse.ArgumentTypeError("choose an interval of at most 365d")
    return seconds


def arguments():
    parser = argparse.ArgumentParser(prog="docket", allow_abbrev=False,
        description="Leave a reminder with the local service. Inspect it from the same DOCKET_HOME.",
        epilog="Example: docket watch report.zip --checks 5 --every 20m "
               "--then 'Verify the download before unpacking.' "
               "Checks stop after five attempts. See watch -h for expiry notices.")
    parser.add_argument("--version", action="version", version="docket 0.5.0")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, description, example=""):
        return commands.add_parser(name, help=description, description=description,
            epilog=f"Example: docket {name} {example}", allow_abbrev=False)

    serve = command("serve", "run with receivers from DOCKET_HOME/config.toml")
    serve.add_argument("--port", type=int, help="single local OpenCode shortcut without config.toml")
    destinations = command("receivers", "list loaded destinations for --via")
    listing = command("list", "show outstanding work and delivery problems by directory, group or owner",
                      "--owner run-42 --json  # see jobs[].id and jobs[].can_cancel")
    scope = listing.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true", help="include other groups and directories")
    listing.add_argument("--history", action="store_true", help="include finished and cancelled work")
    scope.add_argument("--group", help="show this group instead of the current directory")
    scope.add_argument("--owner", help="show this DOCKET_OWNER across all groups and directories")
    views = [listing, destinations]
    for name, description in [
        ("show", "inspect the commitment, observations and receipts"),
        ("cancel", "stop future checks and unsent notices silently"),
        ("recheck", "look for an uncertain receipt again without resending"),
    ]:
        view = command(name, description, "ID")
        view.add_argument("id", help="full ID from docket list")
        views.append(view)

    for name, description, example in [
        ("watch", "wake once for a nonempty regular file (including an existing one)", "report.zip --checks 5 --every 20m"),
        ("notes", "report new *.md filenames until CLOSED or the check limit", "review --checks 60"),
        ("after", "wake once after a delay", "5m"),
        ("at", "wake once at an absolute time with offset", "2027-01-01T12:00Z"),
        ("every", "wake repeatedly, even without a change", "20m --times 3"),
    ]:
        sub = command(name, description, example + " --then 'Check the report.'")
        if name in ("watch", "notes"):
            sub.add_argument("path", type=Path, help="final path" if name == "watch" else "review directory")
            sub.add_argument("--every", type=duration, default=60, help="first and subsequent checks (default 1m)")
            sub.add_argument("--checks", type=int, required=True,
                             help="finite check budget; 5 checks at 20m cover about 100m plus downtime")
            sub.add_argument("--notify-expiry", action="store_true",
                             help="send one summary on a final miss (default: stop silently)")
        elif name == "at":
            sub.add_argument("when", type=datetime.fromisoformat, help="ISO 8601 with Z or UTC offset")
        else:
            sub.add_argument("delay", type=duration, help="duration, e.g. 30s, 20m, 2h or 1d")
            if name == "every":
                sub.add_argument("--times", dest="checks", type=int, required=True, help="number of wakes")
        sub.add_argument("--then", dest="purpose", required=True, help="why and what to do on waking")
        sub.add_argument("--via", help="name from docket receivers (default: DOCKET_RECEIVER or configured default)")
        sub.add_argument("--to", help="ses_... or pi/SESSION_ID (default: current session)")
        sub.add_argument("--group", help="label (default: current directory). Set DOCKET_OWNER to tag "
                         "work across groups; find it with docket list --owner RUN")
        views.append(sub)
    for view in views:
        view.add_argument("--json", action="store_true", help="machine-readable result (docs/json.md, v1)")
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)
    return parser.parse_args()


def arm(db, database, args):
    budget = getattr(args, "checks", 1)
    if not 1 <= budget <= 100000:
        raise ValueError("choose a count between 1 and 100000")
    if not args.purpose.strip():
        raise ValueError("give the recipient a commitment with --then")
    owner = os.getenv("DOCKET_OWNER")
    if owner is not None and not owner.strip():
        raise ValueError("set DOCKET_OWNER to a nonblank run ID or unset it")
    now = time.time()
    subject = interval = None
    if args.command == "at":
        if not args.when.tzinfo or args.when.timestamp() <= now:
            raise ValueError("use a future time with a UTC offset, e.g. 2027-01-01T12:00Z")
        due = args.when.timestamp()
        # A timestamp near year 9999 can fall outside the printable range in UTC.
        schedule.timestamp(due)
    elif args.command in ("watch", "notes"):
        subject = str(args.path.absolute())
        interval = args.every
        due = now + interval
    else:
        interval = args.delay
        due = now + interval
    key = secrets.token_hex(8)
    with db:
        # Select and save one consistent route, even across a service restart.
        db.execute("BEGIN IMMEDIATE")
        if not service_ready(database):
            raise ValueError("service stopped; start docket serve before arming")
        receiver, destination, session = receivers.select(db, args.via, args.to)
        db.execute("""
            INSERT INTO jobs(id,created,group_name,owner,receiver,destination,session,purpose,kind,subject,
                             interval,budget,notify_expiry,due) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (key, now, args.group or str(Path.cwd()), owner, receiver, destination, session, args.purpose,
              args.command, subject, interval, budget, getattr(args, "notify_expiry", False), due))
    return key


def decode(row):
    # Keep the CLI contract independent of private columns and schema additions.
    job = {name: row[name] for name in (
        "id", "created", "group_name", "session", "purpose", "kind", "subject",
        "interval", "budget", "notify_expiry", "state", "due", "checks", "problem",
    )}
    for name in ("owner", "receiver", "destination"):
        job[name] = row[name] if name in row.keys() else None
    job["can_cancel"] = job["state"] in CANCELLABLE
    for field in ("observations", "seen"):
        job[field] = json.loads(row[field])
    return job


def inspect_job(db, key):
    # Read the schedule and its receipts from the same snapshot.
    db.execute("BEGIN")
    row = db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError(f"unknown ID {key}; see docket list --all --history")
    job = decode(row)
    job["notices"] = [dict(r) for r in db.execute(
        "SELECT id,job,step,created,text,accepted,receipt FROM notices WHERE job=? ORDER BY step", (key,))]
    # A slow reader of stdout must never keep the service from committing.
    db.commit()
    return job


def summary(job):
    due = f" next {schedule.timestamp(job['due'])}" if job["due"] is not None else ""
    subject = f" {job['subject']}" if job["subject"] else ""
    state = job["state"]
    owner = f"  owner: {job['owner']}" if job["owner"] else ""
    print(f"{job['id']}  {state}  {job['group_name']} → {job['receiver'] or 'unbound'} / {job['session']}{owner}")
    print(f"  {job['kind']}{subject} {job['checks']}/{job['budget']}{due} · {job['purpose']}")
    if job["kind"] in ("watch", "notes"):
        expiry = "notify on final miss" if job["notify_expiry"] else "silent on expiry"
        print(f"  Check every {job['interval']}s; {expiry}. Observed: {job['observations']}")
    if job["problem"]:
        print(f"  {job['problem']}")
    if state == "uncertain":
        print(f"  Check the original session; docket recheck {job['id']} looks without sending.")
    elif state == "failed":
        print("  Check the recipient and receiver configuration before scheduling a replacement.")


def client(db, args, database):
    running = service_ready(database)
    if not running:
        print("Service stopped. Saved work resumes with docket serve.", file=sys.stderr)
    if args.command == "receivers":
        rows = [dict(row) for row in db.execute(
            "SELECT name,handler,address,is_default FROM receivers ORDER BY name")]
        if args.json:
            emit(running=running, receivers=rows)
        else:
            for row in rows:
                default = " (default)" if row["is_default"] else ""
                print(f"{row['name']}{default}  {row['handler']}  {row['address']}")
        return
    if args.command == "list":
        scope, params = "1", ()
        if args.owner is not None:
            if not args.owner.strip():
                raise ValueError("use a nonblank run ID with --owner")
            # Before the first 0.5 service start, all saved jobs are unowned.
            if "owner" in {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}:
                scope, params = "owner=?", (args.owner,)
            else:
                scope = "0"
        elif not args.all:
            scope, params = "group_name=?", (args.group or str(Path.cwd()),)
        rows = [decode(row) for row in db.execute(f"""
            SELECT * FROM jobs WHERE {scope}
            AND (? OR state NOT IN ('accepted','cancelled','expired','closed')) ORDER BY created,id
        """, (*params, args.history))]
        if args.json:
            emit(running=running, jobs=rows)
        else:
            for row in rows:
                summary(row)
            if not rows:
                print("No matching work. See docket list --all --history for all records.")
        return
    if args.command in ("cancel", "recheck"):
        with db:
            if args.command == "cancel":
                result = db.execute("UPDATE jobs SET state='cancelled', due=NULL, problem=NULL "
                                    "WHERE id=? AND state IN (?,?,?)", (args.id, *CANCELLABLE))
            else:
                result = db.execute("UPDATE jobs SET state='checking', due=? "
                                    "WHERE id=? AND state='uncertain'", (time.time(), args.id))
        if not result.rowcount:
            state = inspect_job(db, args.id)["state"]
            raise ValueError(f"cannot {args.command} {args.id}: {state}; see docket show {args.id}")
    if args.command not in ("show", "cancel", "recheck"):
        args.id = arm(db, database, args)
    job = inspect_job(db, args.id)
    if args.json:
        emit(**job)
        return
    summary(job)
    if job.get("destination"):
        print(f"  Destination: {job['destination']}")
    for notice in job["notices"]:
        receipt = "no receipt"
        if notice["accepted"] is not None:
            receipt = f"accepted ({notice['receipt']}) at {schedule.timestamp(notice['accepted'])}"
        print(f"  {notice['id']} · {receipt}\n{notice['text']}")
    if job["can_cancel"]:
        print(f"  Stop: docket cancel {job['id']}")


def run():
    args = arguments()
    os.umask(0o077)
    home = Path(os.getenv("DOCKET_HOME", "~/.local/state/docket")).expanduser()
    serving = args.command == "serve"
    with open_state(home, serving) as (db, database):
        if serving:
            default, routes = receivers.load(home, args.port)
            db.executescript(schedule.SCHEMA)
            active = receivers.configure(db, default, routes, args.port)
            mark_ready(database)
            schedule.run(db, active)
            return
        client(db, args, database)


def main():
    try:
        run()
    except (OSError, ValueError, sqlite3.Error) as exc:
        sys.exit(f"docket: {exc}")
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
