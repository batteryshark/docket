"""Local pi-a2a machine v1. Only a saved transcript entry counts as acceptance."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


class Pi:
    @staticmethod
    def target(value):
        if value is None:
            value = "pi/" + os.getenv("PI_SESSION_ID", "")
        if not re.fullmatch(r"pi/[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value):
            raise ValueError("use --to pi/SESSION_ID or run from a Pi shell with PI_SESSION_ID")
        return value

    def __init__(self, companion, mailbox):
        if not Path(companion).is_absolute() or not Path(mailbox).is_absolute():
            raise ValueError("use absolute paths for the pi-a2a companion (cli.mjs) and mailbox")
        node = shutil.which("node")
        if not node or not Path(companion).is_file():
            raise ValueError("install Node.js and point companion at pi-a2a's cli.mjs")
        self.command = [node, companion, "machine"]
        self.address = str(Path(mailbox).resolve())
        reply = self.request("capabilities")
        caps = reply.get("capabilities")
        if (not isinstance(caps, dict) or caps.get("contract") != "pi-a2a-external-v1"
                or "queue" not in caps.get("delivery", []) or caps.get("expectReply") is not False):
            raise ValueError("expected pi-a2a machine v1 with queued no-reply delivery")

    def request(self, op, **fields):
        frame = json.dumps({"v": 1, "op": op, **fields}).encode()
        try:
            result = subprocess.run(self.command, input=frame, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=5,
                                    env={"PI_A2A_STATE": self.address})
        except subprocess.TimeoutExpired:
            raise ValueError(f"pi-a2a {op} timed out") from None
        if not result.stdout or len(result.stdout) > 8192:
            raise ValueError(f"missing or oversized pi-a2a {op} response")
        try:
            reply = json.loads(result.stdout)
        except (ValueError, RecursionError):
            raise ValueError(f"invalid pi-a2a {op} JSON") from None
        if (not isinstance(reply, dict) or reply.get("v") != 1
                or reply.get("ok") is not (result.returncode == 0)):
            raise ValueError(f"invalid pi-a2a {op} response")
        return reply

    def send(self, session, notice):
        if len(notice["text"].encode()) > 32768:
            return "failed", "Pi notice exceeds 32768 UTF-8 bytes; shorten the instruction or batch"
        reply = self.request("send", caller="docket", id=notice["id"], to=session,
                             text=notice["text"], delivery="queue", expectReply=False)
        if not reply["ok"] and reply["error"] in (
            "SCHEMA", "INVALID_JSON", "INPUT_LIMIT", "INPUT_TIMEOUT", "UNAVAILABLE",
            "UNSUPPORTED_TARGET", "UNSUPPORTED_SECURITY", "CAPACITY", "CONFLICT", "CANCELLED",
        ):
            return "failed", f"pi-a2a rejected the notice: {reply['error']}"
        return self.receipt(reply, notice)

    def lookup(self, session, notice):
        # Status is keyed by OS account + caller + ID. Never repeat a possible send.
        reply = self.request("status", caller="docket", id=notice["id"])
        return self.receipt(reply, notice)

    @staticmethod
    def receipt(reply, notice):
        if not reply["ok"]:
            return "uncertain", f"pi-a2a: {reply['error']}"
        receipt = reply["receipt"]
        state, evidence = receipt["state"], receipt["evidence"]
        if state == "consumed" and evidence == "saved_exact" and receipt["facts"]["consumed"] is True:
            return "accepted", "saved_exact"
        detail = f"pi-a2a: {state} ({evidence})"
        if state in ("failed", "cancelled"):
            return "failed", detail
        # A busy Pi can hold a follow-up in memory. Bound automatic status work
        # even if the process dies after claiming it. A recheck never sends.
        if state in ("admitted", "injected", "uncertain") and time.time() < notice["created"] + 300:
            return "checking", detail
        return "uncertain", detail
