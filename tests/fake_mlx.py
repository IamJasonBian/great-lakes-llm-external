"""Stand-in for mlx_lm.server on MLX_PORT: same /v1/models shape and the same text-only rejection.

Replies to a chat request with the received messages as JSON, so tests can see what the GPU would get.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "ornith-ai/Ornith-1.5-35B-A3B-MLX-4bit"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        for m in req["messages"]:
            if isinstance(m["content"], list) and any(p.get("type") != "text" for p in m["content"]):
                return self._json(404, {"error": "Only 'text' content type is supported."})  # recorded 11 Nov
        self._json(200, {"choices": [{"index": 0, "finish_reason": "stop",
                                      "message": {"role": "assistant", "content": json.dumps(req["messages"])}}]})


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
