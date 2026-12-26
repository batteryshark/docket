"""Verify OpenChamber cookie-authenticated Docket delivery and 401 re-login."""
import http.server
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from docket import receivers
from docket.handlers.opencode import OpenChamber
from docket.schedule import Offline


class FakeOpenChamber(http.server.BaseHTTPRequestHandler):
    token = "tok1"
    inbox = []
    logins = 0

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/auth/session":
            if body.get("password") != "secret-pw":
                self.send_response(401)
                self.end_headers()
                return
            FakeOpenChamber.logins += 1
            self.send_response(200)
            self.send_header("Set-Cookie", f"oc_session={FakeOpenChamber.token}; HttpOnly; Path=/")
            self.end_headers()
            self.wfile.write(b'{"authenticated":true}')
            return
        if self.headers.get("Cookie") != f"oc_session={FakeOpenChamber.token}":
            self.send_response(401)
            self.end_headers()
            return
        if self.path.startswith("/api/session/") and self.path.endswith("/synthetic"):
            sid = self.path.split("/")[3]
            item = {
                "id": body["id"],
                "sessionID": sid,
                "type": "synthetic",
                "delivery": body["delivery"],
                "payload": {"text": body["text"]},
            }
            FakeOpenChamber.inbox.append(item)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": item}).encode())
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        if self.headers.get("Cookie") != f"oc_session={FakeOpenChamber.token}":
            self.send_response(401)
            self.end_headers()
            return
        if self.path.endswith("/inbox"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": FakeOpenChamber.inbox}).encode())
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


class OpenChamberHandlerTest(unittest.TestCase):
    def setUp(self):
        FakeOpenChamber.token = "tok1"
        FakeOpenChamber.inbox = []
        FakeOpenChamber.logins = 0
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenChamber)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.pw = Path(self.tmp.name, "pw")
        self.pw.write_text("secret-pw\n")
        self.old_env = os.environ.get("OPENCHAMBER_UI_PASSWORD_FILE")
        self.old_oc = os.environ.get("OPENCODE_PASSWORD")
        os.environ["OPENCHAMBER_UI_PASSWORD_FILE"] = str(self.pw)
        os.environ.pop("OPENCODE_PASSWORD", None)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()
        if self.old_env is None:
            os.environ.pop("OPENCHAMBER_UI_PASSWORD_FILE", None)
        else:
            os.environ["OPENCHAMBER_UI_PASSWORD_FILE"] = self.old_env
        if self.old_oc is not None:
            os.environ["OPENCODE_PASSWORD"] = self.old_oc

    def test_send_lookup_and_relogin_after_restart(self):
        h = OpenChamber(f"http://127.0.0.1:{self.port}")
        notice = {"id": "msg_abc_1", "text": "hello from docket"}
        self.assertEqual(h.send("ses_123", notice), ("accepted", "queue"))
        self.assertEqual(FakeOpenChamber.logins, 1)
        self.assertEqual(h.lookup("ses_123", notice), ("accepted", "queue"))
        # Simulate OpenChamber restart invalidating the old cookie.
        FakeOpenChamber.token = "tok2"
        notice2 = {"id": "msg_abc_2", "text": "after restart"}
        self.assertEqual(h.send("ses_123", notice2), ("accepted", "queue"))
        self.assertEqual(FakeOpenChamber.logins, 2)

    def test_auto_selects_openchamber_handler_for_port(self):
        default, routes = receivers.load(Path(self.tmp.name), self.port)
        self.assertEqual(default, "local")
        self.assertEqual(routes["local"][0], "openchamber")
        self.assertIsInstance(routes["local"][1], OpenChamber)

    def test_offline_raises_offline(self):
        h = OpenChamber("http://127.0.0.1:1")
        with self.assertRaises(Offline):
            h.send("ses_123", {"id": "msg_x_1", "text": "offline"})


if __name__ == "__main__":
    unittest.main()
