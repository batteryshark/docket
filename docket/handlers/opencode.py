"""Stock OpenCode 2.6.3 synthetic queue. No automatic HTTP retries."""
import base64
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit

from ..schedule import Offline


class OpenCode:
    @staticmethod
    def target(value):
        session = value if value is not None else os.getenv("OPENCODE_SESSION_ID")
        if not session or not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", session):
            raise ValueError("use --to ses_... or run from an OpenCode session")
        return session

    def __init__(self, url, password_env="OPENCODE_PASSWORD"):
        if not isinstance(url, str) or any(c.isspace() for c in url):
            raise ValueError("provide an OpenCode server URL")
        origin = urlsplit(url)
        if (origin.scheme not in ("http", "https") or not origin.hostname
                or origin.username is not None or origin.path not in ("", "/")
                or origin.query or origin.fragment or origin.port == 0):
            raise ValueError("use a server origin such as https://code.example.org:443")
        if origin.scheme == "http" and origin.hostname != "localhost":
            try:
                local = ipaddress.ip_address(origin.hostname).is_loopback
            except ValueError:
                local = False
            if not local:
                raise ValueError("remote OpenCode requires HTTPS or a loopback tunnel")
        if not isinstance(password_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", password_env):
            raise ValueError("password_env must name an environment variable")
        password = os.getenv(password_env)
        if not password:
            raise ValueError(f"set {password_env} in the service environment")
        token = base64.b64encode(f"opencode:{password}".encode()).decode()
        self.headers = {"Authorization": "Basic " + token, "Content-Type": "application/json"}
        self.address = url.rstrip("/")
        self.connection = HTTPSConnection if origin.scheme == "https" else HTTPConnection
        self.host = origin.hostname
        self.port = origin.port or self.connection.default_port

    def request(self, method, path, body=None):
        conn = self.connection(self.host, self.port, timeout=5)
        try:
            try:
                conn.connect()
            except OSError as exc:
                # Only a failed connect proves we didn't send a request.
                raise Offline(str(exc)) from exc
            conn.request(method, "/api/session/" + path, json.dumps(body) if body else None,
                         self.headers)
            response = conn.getresponse()
            if response.status != 200:
                return response.status, None
            return 200, json.load(response)["data"]
        except HTTPException as exc:
            raise OSError(f"OpenCode protocol error: {exc}") from exc
        finally:
            conn.close()

    def send(self, session, notice):
        status, item = self.request("POST", session + "/synthetic", {
            "id": notice["id"], "text": notice["text"], "delivery": "queue",
        })
        if status in (400, 401, 404):
            return "failed", f"OpenCode rejected the notice (HTTP {status})"
        if status != 200:
            return "uncertain", f"OpenCode HTTP {status}"
        return self.receipt(session, notice, item)

    def lookup(self, session, notice):
        # An item can move from inbox to transcript between the two reads.
        status, inbox = self.request("GET", session + "/inbox")
        if status == 200:
            for item in inbox:
                if item["id"] == notice["id"]:
                    return self.receipt(session, notice, item)
        status, message = self.request("GET", session + "/message/" + notice["id"])
        if status != 200:
            return "uncertain", f"No matching receipt in inbox or transcript (HTTP {status})"
        if (message["id"] == notice["id"] and message["type"] == "synthetic"
                and message["text"] == notice["text"]):
            return "accepted", "transcript"
        return "uncertain", "Transcript entry differs from the saved notice"

    @staticmethod
    def receipt(session, notice, item):
        if (item["sessionID"] == session and item["id"] == notice["id"]
                and item["type"] == "synthetic" and item["delivery"] == "queue"
                and item["payload"]["text"] == notice["text"]):
            return "accepted", "queue"
        return "uncertain", "Queue receipt differs from the saved notice"
