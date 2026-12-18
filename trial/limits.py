"""Deliberately break delivery and compare the ledger to stock OpenCode."""
from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import select
import sqlite3
import subprocess
from threading import Event, Thread
import time


def cli(*args):
    return json.loads(subprocess.check_output(["docket", *args, "--json"]))


def wait_for(key, condition):
    until = time.monotonic() + 12
    while time.monotonic() < until:
        row = cli("show", key)
        if condition(row):
            return row
        time.sleep(0.15)
    raise AssertionError(row)


def storage(daemon):
    # Simulate one new condition written by a newer CLI sharing this schema.
    db = sqlite3.connect("/tmp/docket/docket.db")
    with db:
        db.execute("""INSERT INTO jobs(id,created,group_name,session,purpose,kind,interval,
                                       budget,notify_expiry,due,receiver,destination)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                   ("future", 0, "trial", "ses_trial", "Compare reports", "both_files", 60, 5, 0, 0,
                    "local", "opencode:http://127.0.0.1:63905"))
    wait_for("future", lambda j: j["state"] != "waiting")
    # Fill a real output pipe. Leave the CLI blocked while its own check comes due.
    reader = subprocess.Popen(["docket", "watch", "missing", "--every", "2s", "--checks", "1",
                               "--to", "ses_trial", "--then", "x" * 100000, "--json"],
                              stdout=subprocess.PIPE, pipesize=4096)
    try:
        assert select.select([reader.stdout], [], [], 5)[0]
        time.sleep(8)
        assert reader.poll() is None
        states = dict(db.execute("SELECT kind,state FROM jobs"))
        assert daemon.poll() is None and states["watch"] == "expired", states
        assert states["both_files"] == "unsupported" and not db.execute("SELECT 1 FROM notices").fetchone()
    finally:
        reader.communicate(timeout=5)
    print("Unread output did not block a due check. Unknown condition stopped without a notice.")
    assert cli("cancel", "future")["state"] == "cancelled"


class BreakReplies(BaseHTTPRequestHandler):
    """First POST gets through but loses its reply. Second never reaches OpenCode."""
    def log_message(self, *args):
        pass

    def forward(self):
        conn = HTTPConnection("127.0.0.1", 63905, timeout=5)
        try:
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            conn.request(self.command, self.path, data, dict(self.headers))
            response = conn.getresponse()
            status, body = response.status, response.read()
        finally:
            conn.close()
        if self.command == "POST" and self.server.posts == 1:
            assert status == 200, body
            self.server.admitted.set()
            self.server.release.wait(10)
            return
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body)

    do_GET = forward

    def do_POST(self):
        self.server.posts += 1
        if self.server.posts != 2:
            self.forward()


def recovery(api, started, service, transcript, receiver, calls):
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), BreakReplies)
    proxy.posts = 0
    proxy.admitted, proxy.release = Event(), Event()
    Thread(target=proxy.serve_forever, daemon=True).start()
    command = [*service[:-1], str(proxy.server_port)]
    with started(command, b"Docket running") as daemon:
        key = cli("watch", "missing", "--checks", "5", "--every", "1s", "--notify-expiry",
                  "--then", "Compare the two designs.")["id"]
        assert proxy.admitted.wait(10)
        assert cli("show", key)["state"] == "sending"
        late = subprocess.run(["docket", "cancel", key], capture_output=True)
        assert late.returncode != 0 and b"sending" in late.stderr
        daemon.kill()
        daemon.wait()
        proxy.release.set()
    print("Killed Docket after admission but before it could receive the reply. Late cancel refused.")
    original, = [m for m in transcript(receiver) if m["type"] == "synthetic"]
    assert "absent: 5" in original["text"] and len(calls) == 1
    print(original["text"])
    other = api("session", {"title": "Reviewer"})["id"]
    with started(command, b"Docket running"):
        found = wait_for(key, lambda j: j["state"] == "accepted")
        receipt, = found["notices"]
        assert receipt["receipt"] == "transcript" and receipt["id"] == original["id"]
        assert found["session"] == receiver and proxy.posts == 1
        print("Recovered the exact transcript message, one POST despite restart and same-title session.")
        unknown = cli("after", "1s", "--then", "Check the report.")["id"]
        wait_for(unknown, lambda j: j["state"] == "uncertain")
        cli("recheck", unknown)
        wait_for(unknown, lambda j: j["state"] == "uncertain")
        assert proxy.posts == 2
        missing = cli("after", "1s", "--to", "ses_gone", "--then", "Does not exist.")["id"]
        rejected = wait_for(missing, lambda j: j["state"] == "failed")
        assert "404" in rejected["problem"] and proxy.posts == 3
        subprocess.run(["docket", "list"], check=True)
        assert not api(f"session/{other}/message") and len(calls) == 1
        print("Missing receipt stayed uncertain after lookup. Missing session failed. Neither was replayed.")
    proxy.shutdown()


def schedules(transcript, receiver, calls):
    review = Path("review")
    review.mkdir()
    (review / "one.md").write_text("First question.")
    notes = cli("notes", "review", "--checks", "12", "--every", "1s", "--notify-expiry",
                "--then", "Route these review notes.")["id"]
    cancelled = cli("watch", "missing", "--every", "1s", "--checks", "3", "--notify-expiry",
                    "--then", "This should stay silent.")["id"]
    wait_for(cancelled, lambda j: j["checks"] == 1)
    assert cli("cancel", cancelled)["state"] == "cancelled"
    wait_for(notes, lambda j: len(j["notices"]) == 1)
    (review / "two.md").write_text("Second question.")
    wait_for(notes, lambda j: len(j["notices"]) == 2)
    (review / "CLOSED").touch()
    (review / "three.md").write_text("Too late.")
    quiet = cli("watch", "missing", "--every", "1s", "--checks", "2", "--then", "Silent expiry.")["id"]
    repeat = cli("every", "2s", "--times", "2", "--group", "upkeep", "--then", "Review progress.")["id"]
    when = datetime.fromtimestamp(time.time() + 2, timezone.utc).isoformat()
    alarm = cli("at", when, "--group", "decisions", "--then", "Prepare decision.")["id"]
    timer = cli("after", "1s", "--then", "Follow up.")["id"]
    assert repeat not in {j["id"] for j in cli("list")["jobs"]}
    assert {alarm, repeat} <= {j["id"] for j in cli("list", "--all")["jobs"]}
    watch = cli("watch", "last", "--every", "2s", "--checks", "5", "--notify-expiry",
                "--then", "Verify the report.")["id"]
    wait_for(watch, lambda j: j["checks"] == 4)
    Path("last").write_text("final")
    match = wait_for(watch, lambda j: j["state"] == "accepted")
    assert match["observations"] == {"absent": 4, "present": 1}
    assert "Observed /tmp/last" in match["notices"][0]["text"]
    print("Last check matched. Four misses, one normal wake, no expiry wake.")
    assert cli("show", quiet)["state"] == "expired"
    assert cli("show", cancelled)["state"] == "cancelled"
    assert cli("show", notes)["state"] == "closed"
    assert not cli("list", "--all")["jobs"]
    wakes = [m["text"] for m in transcript(receiver) if m["type"] == "synthetic"]
    assert len(wakes) == len(calls) == 7, wakes
    for key, count in [(notes, 2), (repeat, 2), (watch, 1), (alarm, 1), (timer, 1)]:
        assert sum(key in text for text in wakes) == count, wakes
    for name, count in [("one.md", 1), ("two.md", 1), ("three.md", 0)]:
        assert sum(name in text for text in wakes) == count
    print("Timer once, alarm once, recurring review twice. Cancellation and plain expiry silent.")
    print("Two notes, two wakes without rearming. CLOSED suppressed a third note and expiry.")
