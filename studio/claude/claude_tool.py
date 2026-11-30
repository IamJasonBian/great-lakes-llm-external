"""OpenAPI tool server exposing Claude Code as one tool for Open WebUI.

Listens on 127.0.0.1:8092. POST /ask_claude_code {"task": ..., "model": "opus|sonnet|haiku"}
forwards to the Claude Code wrapper (:8091) and returns {"answer": ...}.
"""
import json
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WRAPPER = "http://127.0.0.1:8091/v1/chat/completions"
SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "Claude Code", "version": "1.0.0",
             "description": "Delegate a task to Claude Code (Anthropic) running on this machine."},
    "servers": [{"url": "http://127.0.0.1:8092"}],
    "paths": {"/ask_claude_code": {"post": {
        "operationId": "ask_claude_code",
        "summary": "Ask Claude Code to do a task or answer a hard question; returns its final answer.",
        "requestBody": {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "required": ["task"],
            "properties": {
                "task": {"type": "string", "description": "Self-contained task or question for Claude Code."},
                "model": {"type": "string", "enum": ["opus", "sonnet", "haiku"], "default": "sonnet",
                          "description": "Claude model to use."},
            }}}}},
        "responses": {"200": {"description": "Claude Code's answer", "content": {"application/json": {"schema": {
            "type": "object", "properties": {"answer": {"type": "string"}}}}}}},
    }}},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{time.strftime('%F %T')} {fmt % args}", flush=True)

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/") in ("/openapi.json", ""):
            return self._json(200, SPEC)
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.rstrip("/") != "/ask_claude_code":
            return self._json(404, {"error": "not found"})
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        model = args.get("model") or "sonnet"
        req = urllib.request.Request(WRAPPER, headers={"Content-Type": "application/json"}, data=json.dumps({
            "model": f"claude-code/{model}", "messages": [{"role": "user", "content": args.get("task", "")}],
        }).encode())
        try:
            out = json.load(urllib.request.urlopen(req, timeout=600))
            self._json(200, {"answer": out["choices"][0]["message"]["content"]})
        except Exception as e:
            self._json(502, {"answer": f"Claude Code call failed: {type(e).__name__}: {e}"})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8092), Handler).serve_forever()
