"""Only the streaming tool-call subset used by the isolated OpenCode trial."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread


def shell(name, command):
    return {"tool_calls": [{
        "index": 0, "id": name, "type": "function",
        "function": {"name": "shell", "arguments": json.dumps({"command": command})},
    }]}


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        messages = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
        self.server.calls.append(messages[-1])
        delta = self.server.reply(messages[-1])
        reason = "tool_calls" if "tool_calls" in delta else "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, finish in [({"role": "assistant", **delta}, None), ({}, reason)]:
            chunk = {"id": "test", "object": "chat.completion.chunk", "created": 1, "model": "check",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def start(reply):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    server.calls = []
    server.reply = reply
    Thread(target=server.serve_forever, daemon=True).start()
    return server.calls, json.dumps({
        "model": "fixture/check",
        "providers": {"fixture": {
            "env": ["FIXTURE_KEY"], "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"},
            "models": {"check": {"capabilities": {"tools": True}, "limit": {"context": 128000, "output": 4096}}},
        }},
    })
