"""Two independent OpenCode homes, one behind a temporary HTTPS endpoint."""
import base64
from functools import partial
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import ssl
import subprocess
from threading import Thread

from limits import cli, wait_for


class Lab(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        conn = HTTPConnection("127.0.0.1", 63906, timeout=5)
        try:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            conn.request("POST", self.path, data, dict(self.headers))
            response = conn.getresponse()
            self.send_response(response.status)
            self.end_headers()
            self.wfile.write(response.read())
        finally:
            conn.close()


def replay(api, started, engine):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", "key.pem", "-out", "cert.pem"], check=True, stderr=subprocess.PIPE)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain("cert.pem", "key.pem")
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Lab)
    proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)
    Thread(target=proxy.serve_forever, daemon=True).start()
    lab_url = f"https://localhost:{proxy.server_port}"
    local_url = "http://127.0.0.1:63905"
    password = secrets.token_hex(24)
    lab = partial(api, port=63906, authorization="Basic " + base64.b64encode(
        f"opencode:{password}".encode()).decode())
    env = dict(os.environ, HOME="/tmp/lab", OPENCODE_PASSWORD=password)
    service_env = dict(os.environ, LAB_PASSWORD=password, SSL_CERT_FILE="/tmp/cert.pem")
    config = Path("/tmp/docket/config.toml")
    config.parent.mkdir(mode=0o700)
    config.touch(mode=0o600)

    def serve(default, address):
        config.write_text(f"""default = "{default}"
[receivers.desk]
handler = "opencode"
url = "{local_url}"
[receivers.lab]
handler = "opencode"
url = "{address}"
password_env = "LAB_PASSWORD"
""")
        return started(["docket", "serve"], b"Docket running", service_env)

    with started([*engine[:-1], "63906"], b"server listening", env):
        first = api("session", {"title": "Reviewer"})["id"]
        second = lab("session", {"title": "Reviewer"})["id"]
        with serve("lab", lab_url):
            subprocess.run(["docket", "receivers"], check=True)
            key = cli("watch", "published", "--every", "1s", "--checks", "10",
                      "--to", second, "--then", "Review the release.")["id"]
        Path("published").write_text("done")
        with serve("desk", local_url):
            blocked = wait_for(key, lambda j: j["problem"])
            assert blocked["state"] == "ready" and blocked["due"] is None
            assert blocked["destination"] == "opencode:" + lab_url
            print("Repointing lab blocked the old watch before sending.")
        with serve("desk", lab_url):
            wait_for(key, lambda j: j["state"] == "accepted")
            desk = cli("after", "1s", "--to", first, "--then", "Local reminder.")["id"]
            explicit = cli("after", "1s", "--via", "lab", "--to", second,
                           "--then", "Lab reminder.")["id"]
            for job in (desk, explicit):
                wait_for(job, lambda j: j["state"] == "accepted")
            for client, sid, expected in [(api, first, [desk]), (lab, second, [key, explicit])]:
                client(f"experimental/session/{sid}/wait", {})
                messages = client(f"session/{sid}/message")
                wakes = [m["text"] for m in messages if m["type"] == "synthetic"]
                assert len(wakes) == len(expected) and all(any(k in text for text in wakes) for k in expected)
        print("Two separate OpenCode instances. Changed default affected only new work; HTTPS and --via verified.")
    proxy.shutdown()
