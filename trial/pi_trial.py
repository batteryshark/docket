"""Real Pi RPC session, real pi-a2a mailbox, scripted model on loopback."""
import json
import os
from pathlib import Path
import subprocess
from threading import Event

import provider
from limits import cli, wait_for


def rpc(pi, command, **fields):
    print(json.dumps({"type": command, **fields}), file=pi.stdin, flush=True)
    for line in pi.stdout:
        event = json.loads(line)
        if event["type"] == "response":
            assert event["command"] == command and event["success"], event
            return event["data"]
    raise AssertionError("Pi stopped")


def replay(started):
    busy, release, received = Event(), Event(), Event()

    def reply(last):
        if last["role"] == "tool":
            busy.set()
            assert release.wait(20)
            return {"content": "Other work finished."}
        if "Check the score." in str(last["content"]):
            received.set()
            return {"content": "Received."}
        tool = provider.shell("arm", "docket after 1s --then 'Check the score.' --json")
        tool["tool_calls"][0]["function"]["name"] = "bash"
        return tool

    calls, settings = provider.start(reply)
    url = json.loads(settings)["providers"]["fixture"]["settings"]["baseURL"]
    os.environ.update(PI_CODING_AGENT_DIR="/tmp/agent", PI_A2A_STATE="/tmp/mail",
                      PI_TELEMETRY="0", DOCKET_OWNER="run-7")
    Path("agent").mkdir(mode=0o700)
    Path("agent/models.json").write_text(json.dumps({"providers": {"fixture": {
        "baseUrl": url, "api": "openai-completions", "apiKey": "test", "models": [{"id": "check"}],
    }}}))
    # Lose the very first send response after the real companion commits it.
    Path("interrupt.mjs").write_text("""
import fs from 'node:fs';
import { spawnSync } from 'node:child_process';
const input = fs.readFileSync(0);
const result = spawnSync(process.execPath, ['/a2a/cli.mjs', 'machine'], {input});
fs.appendFileSync('calls', JSON.parse(input).op + '\\n');
if (JSON.parse(result.stdout).receipt?.state === 'admitted' && !fs.existsSync('lost')) {
    fs.writeFileSync('lost', '');
    process.kill(process.ppid, 'SIGKILL');
} else process.stdout.write(result.stdout);
process.exitCode = result.status;
""")
    config = Path("docket/config.toml")
    config.parent.mkdir(mode=0o700)
    config.touch(mode=0o600)
    config.write_text("""[receivers.gym]
handler = "pi"
companion = "/tmp/interrupt.mjs"
mailbox = "/tmp/mail"
""")
    command = ["pi", "--mode", "rpc", "--offline", "--model", "fixture/check", "--no-extensions", "-e", "/a2a"]
    service = ["docket", "serve"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as pi:
        try:
            state = rpc(pi, "get_state")
            target = "pi/" + state["sessionId"]
            with started(service, b"Docket running") as daemon:
                rpc(pi, "prompt", message="Schedule a score check.")
                assert busy.wait(10), calls
                job, = cli("list", "--owner", "run-7")["jobs"]
                assert job["session"] == target and job["destination"] == "pi:/tmp/mail"
                assert daemon.wait(timeout=6) == -9
                assert cli("show", job["id"])["state"] == "sending"
            with started(service, b"Docket running"):
                pending = wait_for(job["id"], lambda j: j["state"] == "checking" and "pi-a2a" in j["problem"])
                assert not pending["can_cancel"] and pending["notices"][0]["accepted"] is None
                snapshot = rpc(pi, "get_state")
                assert len(calls) == 2 and snapshot["isStreaming"], (calls, snapshot)
                release.set()
                assert received.wait(5), calls
                saved = wait_for(job["id"], lambda j: j["state"] == "accepted")
                notice, = saved["notices"]
                assert notice["receipt"] == "saved_exact" and len(calls) == 3
                assert Path("calls").read_text().splitlines().count("send") == 1
                transcript = [json.loads(line) for line in Path(state["sessionFile"]).read_text().splitlines()]
                wake, = [i for i, e in enumerate(transcript) if e.get("customType") == "pi-a2a-external-v1"]
                assert "Other work finished." in str(transcript[:wake])
                assert transcript[wake]["content"].endswith(notice["text"])
                print("Pi armed itself. Busy turn finished first. Lost admission reply, one send, exact saved intake.")
            config.write_text(config.read_text().replace("/tmp/interrupt.mjs", "/a2a/cli.mjs"))
            with started(service, b"Docket running"):
                idle = cli("after", "1s", "--to", target, "--then", "Check the score.")["id"]
                admitted = wait_for(idle, lambda j: j["state"] == "checking")
                assert "admitted" in admitted["problem"] and admitted["notices"][0]["receipt"] is None
                saved = wait_for(idle, lambda j: j["state"] == "accepted")
                assert saved["notices"][0]["receipt"] == "saved_exact" and len(calls) == 4
                print("Idle Pi received an explicit handoff. Admission alone did not count.")
        finally:
            release.set()
            pi.terminate()
    with started(service, b"Docket running"):
        gone = cli("after", "1s", "--to", target, "--then", "Stopped campaign.")["id"]
        failed = wait_for(gone, lambda j: j["state"] == "failed")
        assert "UNAVAILABLE" in failed["problem"] and not failed["can_cancel"]
        print("Stopped Pi rejected the notice. No replacement session or retry.")
