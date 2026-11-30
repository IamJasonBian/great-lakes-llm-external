"""OpenAI-compatible chat server that wraps the local Claude Code CLI (`claude -p`).

Listens on 127.0.0.1:8091. Model ids: "claude-code" (CLI default model) or
"claude-code/<model>" (passed to `claude --model`, e.g. claude-code/opus).
Each request is a fresh headless session; prior turns are flattened into the prompt.
"""
import base64
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLAUDE = os.environ.get("CLAUDE_BIN") or os.path.expanduser("~/.local/bin/claude")
WORKDIR = os.environ.get("CLAUDE_WORKDIR") or os.path.expanduser("~/llm/claude-workdir")
MODELS = ["claude-code", "claude-code/opus", "claude-code/sonnet", "claude-code/haiku"]
# Headless `claude -p` cannot prompt for approval, so unlisted tools are silently denied.
# "mcp__browser" allows every tool of the Patchright browser server (browser-mcp/server.py).
ALLOWED_TOOLS = ["WebSearch", "WebFetch", "mcp__browser"]
MCP_CONFIG = os.path.expanduser("~/llm/browser-mcp/mcp.json")
# Dev tools: extra MCP servers (e.g. gbrain) only for allowlisted Open WebUI users. The config holds
# bearer tokens, so it lives outside the repo (see browser-mcp/dev-mcp.example.json). The user's email arrives in
# X-OpenWebUI-User-Email, which Open WebUI sends only with ENABLE_FORWARD_USER_INFO_HEADERS=true.
DEV_MCP_CONFIG = os.path.expanduser(os.environ.get("DEV_MCP_CONFIG", "~/.config/great-lakes/dev-mcp.json"))
DEV_TOOL_USERS = {e.strip().lower() for e in os.environ.get("DEV_TOOL_USERS", "").split(",") if e.strip()}
# Dev users also have WebFetch + browser, so a fetched page could steer the model: allow read-only tools only.
DEV_ALLOWED_TOOLS = [t.strip() for t in os.environ.get(
    "DEV_ALLOWED_TOOLS", "mcp__gbrain__recall,mcp__gbrain__entity,mcp__gbrain__context_pack").split(",") if t.strip()]
WEB_UI_NOTE = ("You are answering through a web chat UI (Open WebUI), not an interactive terminal. "
               "The user cannot approve tool permissions or run slash commands like /permissions; "
               "if a tool is unavailable, say so plainly without suggesting Claude Code settings changes.")

# Image limits, sized for a few users: Open WebUI resends every image in the thread on each turn.
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_IMAGES = 5                  # most recent images per request; older ones become a text note
MAX_EDGE = 1568                 # long-edge px; larger images are downscaled before sending
MAX_IMAGE_BYTES = 10 * 2**20    # decoded size per image
MAX_BODY_BYTES = 50 * 2**20     # whole request body
SLOTS = threading.BoundedSemaphore(4)  # concurrent `claude` processes (~300 MB RSS each)
SLOT_WAIT = 120                 # seconds a request queues for a slot before 503


# The CLI reports an exhausted plan as e.g. "You've hit your 5-hour limit · resets 6:10pm (America/Detroit)".
LIMIT_RE = re.compile(r"hit your .*limit", re.I)

HIDDEN_TOOLS = {"ToolSearch"}  # CLI plumbing (loads deferred tools); not useful to show
INPUT_KEYS = ("query", "url", "command", "pattern", "file_path", "prompt", "description")


def clip(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def summarize_input(inp):
    """One-line view of a tool call's arguments, preferring the field a reader cares about."""
    if not isinstance(inp, dict):
        return clip(inp, 160)
    for key in INPUT_KEYS:
        if inp.get(key):
            return clip(inp[key], 160)
    return clip(json.dumps(inp, ensure_ascii=False), 160)


def summarize_result(block):
    """One-line view of a tool_result: error text, or size plus a short preview."""
    content = block.get("content")
    if isinstance(content, list):
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    content = str(content or "")
    if block.get("is_error"):
        return f"error: {clip(content, 140)}"
    return f"{len(content):,} chars · {clip(content, 100)}" if content else "done"


def text_of(content):
    """Flatten OpenAI message content (string or list of parts) to text."""
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if p.get("type") == "text")


def shrink(data, media_type):
    """Downscale an image so its long edge is at most MAX_EDGE px; return it unchanged if already small."""
    if media_type not in ("image/png", "image/jpeg"):
        return data
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = (os.path.join(tmp, n + "." + media_type.split("/")[1]) for n in ("in", "out"))
        with open(src, "wb") as f:
            f.write(data)
        dims = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", src],
                              capture_output=True, text=True).stdout
        sizes = [int(n) for n in re.findall(r"pixel(?:Width|Height): (\d+)", dims)]
        if not sizes or max(sizes) <= MAX_EDGE:
            return data
        subprocess.run(["sips", "-Z", str(MAX_EDGE), src, "--out", dst], capture_output=True, check=True)
        with open(dst, "rb") as f:
            return f.read()


def image_block(url):
    """Turn an OpenAI image_url into a Claude image block, or a text note when it can't be sent."""
    m = re.match(r"data:(image/[\w.+-]+);base64,(.*)", url or "", re.S)
    if not m:
        if (url or "").startswith(("http://", "https://")):
            return {"type": "image", "source": {"type": "url", "url": url}}
        return {"type": "text", "text": "[image omitted: unsupported source]"}
    media_type = m.group(1)
    if media_type not in IMAGE_TYPES:
        return {"type": "text", "text": f"[image omitted: {media_type} not supported]"}
    try:
        data = base64.b64decode(m.group(2))
    except ValueError:
        return {"type": "text", "text": "[image omitted: invalid base64]"}
    if len(data) > MAX_IMAGE_BYTES:
        return {"type": "text", "text": f"[image omitted: {len(data) // 2**20} MB is over the size limit]"}
    try:
        data = shrink(data, media_type)
    except subprocess.CalledProcessError:
        pass  # send the original; Claude rejects it if it isn't a real image
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.b64encode(data).decode()}}


def blocks_of(content):
    """Convert OpenAI message content into Claude content blocks (text and images, in order)."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    blocks = []
    for part in content or []:
        if part.get("type") == "text":
            blocks.append({"type": "text", "text": part.get("text", "")})
        elif part.get("type") == "image_url":
            blocks.append({"type": "image_url", "url": (part.get("image_url") or {}).get("url")})
    return blocks


def dev_tools(user_email):
    """Return the dev MCP tools this user may call; empty unless allowlisted and configured.

    A missing or unreadable DEV_MCP_CONFIG means no dev tools, never a failed request.

    Args:
        user_email: Open WebUI user email from the forwarded header, or None.

    Returns:
        DEV_ALLOWED_TOOLS entries whose server is defined in DEV_MCP_CONFIG's "mcpServers".
    """
    if not user_email or user_email.strip().lower() not in DEV_TOOL_USERS:
        return []
    try:
        with open(DEV_MCP_CONFIG) as f:
            servers = json.load(f).get("mcpServers") or {}
    except (OSError, ValueError, AttributeError):
        return []
    return [t for t in DEV_ALLOWED_TOOLS if t.split("__")[1:2] and t.split("__")[1] in servers]


def build_command(body, user_email=None):
    """Turn an OpenAI chat request into a `claude -p` argv and a stream-json user message.

    Only the MAX_IMAGES most recent images are sent; older ones become a text note.

    Args:
        body: Parsed chat-completions request.
        user_email: Open WebUI user email; allowlisted users also get the dev MCP servers.

    Returns:
        Tuple of (argv list, stdin line for `--input-format stream-json`).
    """
    msgs = body.get("messages", [])
    system = "\n\n".join(text_of(m["content"]) for m in msgs if m.get("role") == "system")
    turns = [m for m in msgs if m.get("role") in ("user", "assistant")]
    if len(turns) == 1:
        blocks = blocks_of(turns[0]["content"])
    else:
        blocks = []
        for m in turns:
            blocks.append({"type": "text", "text": f"{m['role'].capitalize()}:"})
            blocks += blocks_of(m["content"])
        blocks.append({"type": "text", "text": "Reply as the assistant to the last user message."})
    kept = 0
    for i in reversed(range(len(blocks))):
        if blocks[i]["type"] == "image_url":
            kept += 1
            blocks[i] = (image_block(blocks[i]["url"]) if kept <= MAX_IMAGES
                         else {"type": "text", "text": "[image omitted: earlier in conversation]"})
    blocks = [b for b in blocks if b["type"] != "text" or b["text"]]
    if not blocks:
        raise RuntimeError("empty message: send some text or an image")
    message = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
    dev = dev_tools(user_email)
    argv = [CLAUDE, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--allowedTools", ",".join(ALLOWED_TOOLS + dev),
            "--mcp-config", MCP_CONFIG, *([DEV_MCP_CONFIG] if dev else []), "--strict-mcp-config"]
    model = body.get("model", "claude-code")
    if "/" in model:
        argv += ["--model", model.split("/", 1)[1]]
    argv += ["--append-system-prompt", "\n\n".join(filter(None, [WEB_UI_NOTE, system]))]
    return argv, message


def run_claude(body, user_email=None):
    """Yield (kind, text) pairs from Claude Code; raise RuntimeError on CLI errors.

    kind is "text" for the answer, or "reasoning" for thinking and one-line
    tool-call / tool-result traces (sent as reasoning_content so chat UIs show
    them live in the collapsible thinking block, outside the answer).
    """
    argv, message = build_command(body, user_email)
    os.makedirs(WORKDIR, exist_ok=True)
    proc = subprocess.Popen(argv, cwd=WORKDIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    streamed = False
    names = {}  # tool_use_id -> tool name, for labelling results
    try:
        try:  # image messages exceed the pipe buffer, so this blocks until claude reads them
            proc.stdin.write(message)
            proc.stdin.close()
        except BrokenPipeError:
            proc.wait()
            raise RuntimeError(proc.stderr.read()[-500:] or f"claude exited {proc.returncode} before reading input")
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "stream_event":
                delta = ev.get("event", {}).get("delta", {})
                if delta.get("type") == "text_delta":
                    streamed = True
                    yield "text", delta["text"]
                elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                    yield "reasoning", delta["thinking"]
            elif kind == "assistant":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use" and block.get("name") not in HIDDEN_TOOLS:
                        names[block.get("id")] = block["name"]
                        yield "reasoning", f"\n\n🔧 {block['name']}: {summarize_input(block.get('input'))}\n"
            elif kind == "user":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "tool_result" and block.get("tool_use_id") in names:
                        yield "reasoning", f"↳ {summarize_result(block)}\n"
            elif kind == "result":
                if ev.get("is_error"):
                    raise RuntimeError(ev.get("result") or "claude error")
                if not streamed and ev.get("result"):
                    yield "text", ev["result"]
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    if proc.returncode not in (0, None) and not streamed:
        raise RuntimeError(proc.stderr.read()[-500:] or f"claude exited {proc.returncode}")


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
        if self.path.rstrip("/").endswith("/models"):
            self._json(200, {"object": "list", "data": [
                {"id": m, "object": "model", "created": 0, "owned_by": "claude-code"} for m in MODELS]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": "only /v1/chat/completions is supported"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            while length > 0:  # drain the body; closing with unread data makes the OS send RST, not the 413
                chunk = self.rfile.read(min(length, 2**20))
                if not chunk:
                    break
                length -= len(chunk)
            return self._json(413, {"error": {"message": f"request over {MAX_BODY_BYTES // 2**20} MB",
                                              "type": "request_too_large"}})
        body = json.loads(self.rfile.read(length) or b"{}")
        if not SLOTS.acquire(timeout=SLOT_WAIT):
            return self._json(503, {"error": {"message": "Claude Code is busy; retry shortly",
                                              "type": "server_busy"}})
        try:
            self._chat(body)
        finally:
            SLOTS.release()

    def _chat(self, body):
        user_email = self.headers.get("X-OpenWebUI-User-Email")
        cid, model, created = f"chatcmpl-{uuid.uuid4().hex[:24]}", body.get("model", "claude-code"), int(time.time())

        def chunk(delta, finish=None):
            return {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

        if not body.get("stream"):
            try:
                text = "".join(piece for kind, piece in run_claude(body, user_email) if kind == "text")
            except RuntimeError as e:
                print(f"{time.strftime('%F %T')} claude error model={model}: {e}", flush=True)
                if LIMIT_RE.search(str(e)):
                    return self._json(429, {"error": {"message": str(e), "type": "rate_limit_exceeded"}})
                return self._json(502, {"error": {"message": str(e), "type": "claude_code_error"}})
            return self._json(200, {"id": cid, "object": "chat.completion", "created": created, "model": model,
                                    "choices": [{"index": 0, "finish_reason": "stop",
                                                 "message": {"role": "assistant", "content": text}}],
                                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def send(obj):
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        try:
            send(chunk({"role": "assistant", "content": ""}))
            for kind, piece in run_claude(body, user_email):
                send(chunk({"reasoning_content" if kind == "reasoning" else "content": piece}))
            send(chunk({}, "stop"))
        except RuntimeError as e:
            print(f"{time.strftime('%F %T')} claude error model={model}: {e}", flush=True)
            send(chunk({"content": f"\n[claude-code error: {e}]"}, "stop"))
        except (BrokenPipeError, ConnectionResetError):
            return
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", 8091))), Handler).serve_forever()
