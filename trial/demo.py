"""Offline replay. OpenCode executes the commands; only the decisions are scripted."""
import base64
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
from threading import Event
import time

import provider


def reply(last):
    if scenario in ("--recovery", "--schedules", "--receivers"):
        return {"content": "Received."}
    if last["role"] == "tool":
        if last["tool_call_id"] == "arm":
            armed.append(last["content"])
            if busy:
                return provider.shell("other", "sha256sum /tmp/other.txt")
        if last["tool_call_id"] == "other":
            working.set()
            assert release.wait(15)
        if last["tool_call_id"] == "hash":
            finished.set()
        return {"content": last["content"]}
    if last["content"] == "Watch the report.":
        target = "" if busy else f"--to {receiver}"
        return provider.shell("arm", "docket watch report.ready --every 2s --checks 10 "
                              f"--then 'Fingerprint the report.' {target} --json")
    if "Fingerprint the report." in last["content"] and "Observed /tmp/report.ready" in last["content"]:
        return provider.shell("hash", "sha256sum /tmp/report.ready")
    raise ValueError(last)


@contextmanager
def started(command, banner, env=None):
    with subprocess.Popen(command, stdout=subprocess.PIPE, env=env) as process:
        try:
            line = process.stdout.readline()
            assert line.startswith(banner), line
            yield process
        finally:
            process.terminate()


def api(path, data=None, *, port=63905, authorization=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET" if data is None else "POST", "/api/" + path,
                     None if data is None else json.dumps(data),
                     {"Authorization": authorization or auth, "Content-Type": "application/json"})
        response = conn.getresponse()
        assert response.status in (200, 204), (response.status, response.read())
        if response.status != 204:
            body = json.load(response)
            return body if path == "info" else body["data"]
    finally:
        conn.close()


def transcript(sid):
    api(f"experimental/session/{sid}/wait", {})
    messages = api(f"session/{sid}/message")
    assert messages[0].get("outcome") == "succeeded", messages[:2]
    return messages


def cli(*args):
    return json.loads(subprocess.check_output(["docket", *args, "--json"]))


def publish():
    part = Path("report.part")
    data = secrets.token_bytes(256)
    part.write_bytes(data)
    part.rename("report.ready")
    print("Published report.part → report.ready")
    return hashlib.sha256(data).hexdigest()


def verify(digest):
    assert finished.wait(10), calls[-1]
    messages = transcript(receiver)
    assert messages[1]["content"][0]["text"].strip() == digest + "  /tmp/report.ready"
    wake, = [m for m in messages if m["type"] == "synthetic"]
    item = cli("show", key)
    notice, = item["notices"]
    assert item["state"] == "accepted" and notice["id"] == wake["id"]
    assert notice["text"] == wake["text"]
    assert not api(f"session/{receiver}/inbox")
    assert sum(m["type"] == "user" for m in messages) == int(busy)
    assert len(calls) == (5 if busy else 4)
    print(wake["text"])
    print("One wake. Independently verified SHA-256:", digest)
    return messages, wake


options = ("--busy", "--schedules", "--recovery", "--storage", "--receivers", "--permissions",
           "--contract", "--pi")
if len(sys.argv) > 2 or (sys.argv[1:] and sys.argv[1] not in options):
    sys.exit("Usage: ./demo [" + " | ".join(options) + "]")
scenario = sys.argv[1] if sys.argv[1:] else "handoff"
signal.alarm(60)
os.environ.update(PATH="/src/bin:" + os.environ["PATH"], DOCKET_HOME="/tmp/docket",
                  OPENCODE_PASSWORD=secrets.token_hex(24), FIXTURE_KEY="test",
                  OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1")
service = ["docket", "serve", "--port", "63905"]
if scenario == "--pi":
    import pi_trial
    pi_trial.replay(started)
    sys.exit(0)
if scenario == "--contract":
    import contract
    contract.replay(started, service)
    sys.exit(0)
if scenario == "--permissions":
    import permissions
    permissions.replay(started, service)
    sys.exit(0)
if scenario == "--storage":
    import limits
    with started(service, b"Docket running") as daemon:
        limits.storage(daemon)
    sys.exit(0)

auth = "Basic " + base64.b64encode(("opencode:" + os.environ["OPENCODE_PASSWORD"]).encode()).decode()
calls, os.environ["OPENCODE_CONFIG_CONTENT"] = provider.start(reply)
engine = ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "63905"]
working, release, finished = Event(), Event(), Event()
armed = []
busy = scenario == "--busy"
if scenario == "--receivers":
    import routing
    with started(engine, b"server listening"):
        routing.replay(api, started, engine)
    sys.exit(0)
if scenario in ("--recovery", "--schedules"):
    import limits
    with started(engine, b"server listening"):
        print("Stock OpenCode", api("info")["version"], "·", scenario[2:])
        receiver = api("session", {"title": "Reviewer"})["id"]
        os.environ["OPENCODE_SESSION_ID"] = receiver
        if scenario == "--recovery":
            limits.recovery(api, started, service, transcript, receiver, calls)
        else:
            with started(service, b"Docket running"):
                limits.schedules(transcript, receiver, calls)
    sys.exit(0)
with started(engine, b"server listening"), started(service, b"Docket running") as daemon:
    print("Stock OpenCode", api("info")["version"], "·", "busy" if busy else "handoff")
    sender = api("session", {"title": "Requester"})["id"]
    receiver = sender if busy else api("session", {"title": "Analyst"})["id"]
    other = secrets.token_bytes(128)
    Path("other.txt").write_bytes(other)
    api(f"session/{sender}/prompt", {"text": "Watch the report."})
    if busy:
        assert working.wait(10), calls
    else:
        transcript(sender)
    receipt = json.loads(armed[0])
    key = receipt["id"]
    assert receipt["session"] == receiver and receipt["state"] == "waiting"
    print(sender, "armed", key, "for", receiver)
    if busy:
        digest = publish()
        for _ in range(60):
            inbox = api(f"session/{sender}/inbox")
            if inbox:
                break
            time.sleep(0.1)
        queued, = inbox
        assert queued["delivery"] == "queue"
        print("Notice queued while the requester was working on other.txt.")
        release.set()
        messages, wake = verify(digest)
        prior = messages[messages.index(wake) + 1]
        assert queued["id"] == wake["id"] and prior["finish"] == "stop"
        assert hashlib.sha256(other).hexdigest() in prior["content"][0]["text"]
        print("Unrelated hash finished first. Same session, one user prompt, five provider calls.")
        sys.exit(0)
    assert sender != receiver
    daemon.kill()
    daemon.wait()

print("Requester finished. Killed Docket, stopped OpenCode. Outstanding while offline:")
subprocess.run(["docket", "list"], check=True)
with started(engine, b"server listening"), started(service, b"Docket running"):
    before = cli("show", key)["checks"]
    assert not finished.wait(3.2)
    item, = cli("list")["jobs"]
    assert item["id"] == key and item["checks"] > before and len(calls) == 2
    print("After restart:", item["checks"] - before, "new checks, zero additional provider calls.")
    verify(publish())
    assert not any(m["type"] == "synthetic" for m in transcript(sender))
    print("No user prompt to the analyst. Four provider calls total.")
