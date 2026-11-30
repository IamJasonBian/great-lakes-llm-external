"""Fair dispatcher in front of the single-GPU MLX server.

Listens on 127.0.0.1:8080 (PORT) and forwards to mlx_lm.server on 127.0.0.1:8090 (MLX_PORT).
Lanes: /hermes/v1/... -> "hermes"; any other path (Open WebUI's /v1/...) -> "webui".
Up to DISPATCH_SLOTS generations run at once (mlx_lm batches them); at most
DISPATCH_MAX_QUEUE more wait, and the rest get a 503. When both lanes are waiting,
the lane that was not served last goes next; FIFO within a lane. GETs and claude-code*
models bypass the queue.
Models in A30_MODELS go to a second GPU box at A30_UPSTREAM (llama-server over the tailnet),
which has its own slots and queue. With A30_UPSTREAM unset nothing changes.
Ornith's MLX checkpoint has no vision weights and mlx_lm.server 404s any non-text part,
so images sent to a local model are first described by VISION_MODEL (through the
Claude Code wrapper) and passed on as text.
GET /dispatch/status returns queue state as JSON; the A30 queue is under "backends".
"""
import collections
import concurrent.futures
import hashlib
import http.client
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
UPSTREAM = ("127.0.0.1", int(os.environ.get("MLX_PORT", "8090")))  # mlx_lm.server (local GPU)
CLAUDE_UPSTREAM = ("127.0.0.1", int(os.environ.get("CLAUDE_PORT", "8091")))  # claude_wrapper.py (Claude Code CLI)
# mlx_lm.server lists every cached MLX repo and loads whichever one a request names,
# so only advertise/accept the model the supervisor actually serves.
LOCAL_MODELS = set(os.environ.get("LOCAL_MODELS", "ornith-ai/Ornith-1.5-35B-A3B-MLX-4bit").split(","))
# Second GPU box (NVIDIA A30 running llama-server). "host:port"; empty turns it off.
_a30 = os.environ.get("A30_UPSTREAM", "")
A30_UPSTREAM = (_a30.rsplit(":", 1)[0], int(_a30.rsplit(":", 1)[1])) if _a30 else None
A30_MODELS = set(filter(None, os.environ.get("A30_MODELS", "").split(","))) if A30_UPSTREAM else set()
A30_API_KEY = os.environ.get("A30_API_KEY", "")
A30_SLOTS = int(os.environ.get("A30_SLOTS", "1"))  # must equal llama-server --parallel
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host"}


# GPU slots: generations batched together on the MLX server (measured 7 Nov: 1 slot 43 tok/s total,
# 2 slots 72 tok/s total at 39 tok/s each). Waiting requests past MAX_QUEUE get a fast 503.
SLOTS = int(os.environ.get("DISPATCH_SLOTS", "2"))
MAX_QUEUE = int(os.environ.get("DISPATCH_MAX_QUEUE", "4"))


# Image descriptions for local models. Open WebUI resends every image in the thread on each turn,
# so descriptions are cached by image; failures are not cached and become a text note instead.
VISION_MODEL = os.environ.get("VISION_MODEL", "claude-code/haiku")
VISION_PROMPT = ("Describe this image for a model that cannot see it. Transcribe any visible text verbatim. "
                 "Reply with the description only.")
VISION_TIMEOUT = 120
MAX_IMAGES = 5  # most recent images described per request; older ones become a text note
CAPTIONS = collections.OrderedDict()  # sha256(url) -> description, LRU
CAPTIONS_MAX = 256
CAPTIONS_LOCK = threading.Lock()


def describe(url):
    """Return a text stand-in for one image: its description, or a note saying why there is none."""
    key = hashlib.sha256(url.encode()).hexdigest()
    with CAPTIONS_LOCK:
        if key in CAPTIONS:
            CAPTIONS.move_to_end(key)
            return CAPTIONS[key]
    req = {"model": VISION_MODEL, "messages": [{"role": "user", "content": [
        {"type": "text", "text": VISION_PROMPT}, {"type": "image_url", "image_url": {"url": url}}]}]}
    c = http.client.HTTPConnection(*CLAUDE_UPSTREAM, timeout=VISION_TIMEOUT)
    try:
        c.request("POST", "/v1/chat/completions", body=json.dumps(req), headers={"Content-Type": "application/json"})
        resp = c.getresponse()
        data = json.loads(resp.read() or b"{}")
    except Exception as e:
        return f"[image omitted: image describer unavailable ({type(e).__name__})]"
    finally:
        c.close()
    if resp.status != 200:
        return f"[image omitted: {(data.get('error') or {}).get('message') or f'describer HTTP {resp.status}'}]"
    text = f"[image: {data['choices'][0]['message']['content'].strip()}]"
    with CAPTIONS_LOCK:
        CAPTIONS[key] = text
        while len(CAPTIONS) > CAPTIONS_MAX:
            CAPTIONS.popitem(last=False)
    return text


def inline_images(req):
    """Replace image parts in a chat request with text descriptions, in place.

    Messages that held images are flattened to a single string, which mlx_lm.server accepts.

    Args:
        req: Parsed chat-completions request.

    Returns:
        Number of image parts replaced.
    """
    slots = [(m, i) for m in req.get("messages", []) if isinstance(m.get("content"), list)
             for i, p in enumerate(m["content"]) if isinstance(p, dict) and p.get("type") == "image_url"]
    if not slots:
        return 0
    recent = slots[-MAX_IMAGES:]
    urls = [((m["content"][i].get("image_url") or {}).get("url") or "") for m, i in recent]
    with concurrent.futures.ThreadPoolExecutor(len(urls)) as pool:
        texts = list(pool.map(describe, urls))
    for m, i in slots[:-MAX_IMAGES]:
        m["content"][i] = {"type": "text", "text": "[image omitted: earlier in conversation]"}
    for (m, i), text in zip(recent, texts):
        m["content"][i] = {"type": "text", "text": text}
    for m in {id(m): m for m, _ in slots}.values():
        m["content"] = "\n".join(p.get("text", "") for p in m["content"] if isinstance(p, dict) and p.get("type") == "text")
    return len(slots)


class QueueFull(Exception):
    pass


class Scheduler:
    def __init__(self, slots):
        self.slots = slots
        self.cv = threading.Condition()
        self.queues = {"hermes": collections.deque(), "webui": collections.deque()}
        self.running = {}  # ticket -> started
        self.last = None
        self.served = collections.Counter()
        self.rejected = collections.Counter()
        self.waits = collections.defaultdict(lambda: collections.deque(maxlen=20))

    def _head(self):
        ready = [lane for lane, q in self.queues.items() if q]
        if not ready:
            return None
        lane = next((l for l in ready if l != self.last), ready[0])
        return self.queues[lane][0]

    def acquire(self, lane):
        ticket = (lane, time.time(), object())
        with self.cv:
            if len(self.running) >= self.slots and sum(len(q) for q in self.queues.values()) >= MAX_QUEUE:
                self.rejected[lane] += 1
                raise QueueFull
            self.queues[lane].append(ticket)
            while len(self.running) >= self.slots or self._head() is not ticket:
                self.cv.wait()
            self.queues[lane].popleft()
            self.running[ticket], self.last = time.time(), lane
            self.waits[lane].append(time.time() - ticket[1])
            self.cv.notify_all()
            return ticket

    def release(self, ticket):
        with self.cv:
            self.served[ticket[0]] += 1
            self.running.pop(ticket, None)
            self.cv.notify_all()

    def status(self):
        with self.cv:
            now = time.time()
            runs = sorted(({"lane": t[0], "secs": round(now - st, 1)} for t, st in self.running.items()), key=lambda r: -r["secs"])
            return {
                "running": runs[0] if runs else None,  # oldest; kept for health_log/models_poll
                "running_all": runs,
                "slots": self.slots,
                "max_queue": MAX_QUEUE,
                "queued": {lane: len(q) for lane, q in self.queues.items()},
                "served": dict(self.served),
                "rejected": dict(self.rejected),
                "avg_wait_s": {lane: round(sum(w) / len(w), 1) for lane, w in self.waits.items() if w},
            }


def _a30_auth():
    return {"Authorization": f"Bearer {A30_API_KEY}"} if A30_API_KEY else {}


SCHED = Scheduler(SLOTS)
SCHEDS = {UPSTREAM: SCHED}
if A30_UPSTREAM:
    SCHEDS[A30_UPSTREAM] = Scheduler(A30_SLOTS)


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{time.strftime('%F %T')} {fmt % args}", flush=True)

    def _forward(self, method):
        if self.path.startswith("/hermes/"):
            lane, path = "hermes", self.path[len("/hermes"):]
        else:
            lane, path = "webui", self.path
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else None
        upstream = UPSTREAM
        req = json.loads(body) if body else {}
        model = req.get("model", "")
        if model.startswith("claude-code"):
            upstream = CLAUDE_UPSTREAM  # Claude Code runs in the cloud: no GPU slot needed
        elif model in A30_MODELS:
            upstream = A30_UPSTREAM
        elif model and model not in LOCAL_MODELS:
            return self._error(400, f"model {model!r} is not served here; use one of {sorted(LOCAL_MODELS | A30_MODELS)} or claude-code*")
        elif n := inline_images(req):  # before taking a GPU slot: describing can take a while
            body = json.dumps(req).encode()
            print(f"{time.strftime('%F %T')} images lane={lane} described={n}", flush=True)
        if method == "GET" and path.rstrip("/").endswith("/models"):
            return self._models()
        sched = SCHEDS.get(upstream) if method == "POST" else None
        gpu = "a30" if upstream == A30_UPSTREAM else "studio"
        ticket = None
        if sched:
            try:
                ticket = sched.acquire(lane)
            except QueueFull:
                return self._error(503, f"great-lakes {gpu} GPU is busy ({sched.slots} running, {MAX_QUEUE} waiting); retry shortly")
            print(f"{time.strftime('%F %T')} start lane={lane} gpu={gpu} {path}", flush=True)
        up = None
        try:
            up = http.client.HTTPConnection(*upstream, timeout=5)
            up.connect()  # fail fast when the A30 box is off; generations may then run for minutes
            up.sock.settimeout(900)
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            if upstream == A30_UPSTREAM:
                headers = {k: v for k, v in headers.items() if k.lower() != "authorization"} | _a30_auth()
            if body is not None:
                headers["Content-Length"] = str(len(body))
            up.request(method, path, body=body, headers=headers)
            resp = up.getresponse()
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            self.end_headers()
            while chunk := resp.read1(8192):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # client went away; upstream is closed below
        except Exception as e:
            try:
                self.send_error(502, f"dispatcher upstream error {type(e).__name__}: {e}")
            except Exception:
                pass
        finally:
            if up is not None:
                up.close()
            if ticket is not None:
                sched.release(ticket)
                print(f"{time.strftime('%F %T')} done lane={lane} gpu={gpu}", flush=True)

    def _error(self, code, message):
        out = json.dumps({"error": {"message": message, "type": "invalid_request_error"}}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _models(self):
        """Merge model lists from the local MLX server, the Claude Code wrapper and the A30 box."""
        data = []
        for host in filter(None, (UPSTREAM, CLAUDE_UPSTREAM, A30_UPSTREAM)):
            try:
                c = http.client.HTTPConnection(*host, timeout=5)
                c.request("GET", "/v1/models", headers=_a30_auth() if host == A30_UPSTREAM else {})
                models = json.loads(c.getresponse().read()).get("data", [])
                c.close()
                if host == UPSTREAM:
                    models = [m for m in models if m.get("id") in LOCAL_MODELS]
                elif host == A30_UPSTREAM:
                    models = [m for m in models if m.get("id") in A30_MODELS]
                data += models
            except Exception:
                pass
        out = json.dumps({"object": "list", "data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path == "/dispatch/status":
            status = SCHED.status()  # top level stays the Studio GPU: health_log and models_poll read it
            if A30_UPSTREAM:
                status["backends"] = {"a30": SCHEDS[A30_UPSTREAM].status()}
            body = json.dumps(status).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._forward("GET")

    def do_POST(self):
        self._forward("POST")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Proxy).serve_forever()
