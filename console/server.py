# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp>=3.9"]
# ///
"""A30 Console: localhost-only GPU, terminal and model view for the A30 box."""

import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import re
import shutil
import subprocess
import time
from collections import deque
from pathlib import Path

import aiohttp
from aiohttp import web

# Defaults suit the laptop (loopback, Open Terminal through an ssh tunnel). On the box itself
# a30-console.service sets these to bind the tailnet address and reach Open Terminal directly.
HOST, PORT = os.environ.get("A30_CONSOLE_HOST", "127.0.0.1"), int(os.environ.get("A30_CONSOLE_PORT", 9310))
OT = os.environ.get("A30_CONSOLE_OT", "http://127.0.0.1:18000")
KEY_FILE = os.environ.get("A30_CONSOLE_KEY_FILE")  # read the Open Terminal key locally instead of over ssh
# Public access: a second, loopback-only listener that a Tailscale Funnel points at. The page and the
# read-only GPU and model data need no sign-in there. The terminal is a shell on this box, so on the
# public listener it needs a signed-in session; the password is the single line in PASSWORD_FILE, and
# with no password set the terminal is simply not offered publicly.
PUBLIC_PORT = int(os.environ.get("A30_CONSOLE_PUBLIC_PORT", 0))
PASSWORD_FILE = os.environ.get("A30_CONSOLE_PASSWORD_FILE", "")
SESSION_SECONDS = 30 * 86400
MIN_PASSWORD_CHARS = 5
MAX_LOGIN_FAILURES, LOGIN_WINDOW_S = 5, 300  # across all callers: the Funnel hides who is asking
login_failures: deque[float] = deque(maxlen=MAX_LOGIN_FAILURES)
# ssh host alias of the GPU node, used to read the Open Terminal key when KEY_FILE is not set.
SSH_HOST = os.environ.get("A30_CONSOLE_SSH", "a30")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", SSH_HOST]
# Working directory for Open Terminal commands on the node (its home directory when unset).
REMOTE_CWD = os.environ.get("A30_CONSOLE_CWD", "")
# The llama-server the model panel reads, and the GGUF it serves, as seen from the node.
MODEL_URL = os.environ.get("A30_MODEL_URL", "http://127.0.0.1:8090")
MODEL_FILE = os.environ.get("A30_MODEL_FILE", "~/llm/models/Inkling-2-Mini-UD-Q4_K_M.gguf")
HERE = Path(__file__).parent
CACHE_SECONDS = 2.0
# Pages allowed to call this server from a browser: itself, plus A30_CONSOLE_ORIGINS (comma-separated),
# e.g. a static copy of index.html hosted elsewhere, or a local `hugo server` while testing.
# A30_CONSOLE_HOSTS adds the host:port names the page is opened under (tailnet IP and names).
HOSTS = ({f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
         | set(filter(None, os.environ.get("A30_CONSOLE_HOSTS", "").split(","))))
ORIGINS = ({f"http://{h}" for h in HOSTS}
           | set(filter(None, os.environ.get("A30_CONSOLE_ORIGINS", "").split(","))))

GPU_FIELDS = [
    "name", "util", "mem_used", "mem_total", "temp", "mem_temp",
    "power", "power_limit", "clock", "clock_max", "reasons_mask",
]
GPU_CMD = r"""
echo @@gpu; nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,temperature.memory,power.draw,power.limit,clocks.gr,clocks.max.gr,clocks_event_reasons.active --format=csv,noheader,nounits
echo @@apps; nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits
echo @@q; nvidia-smi -q -d PERFORMANCE,TEMPERATURE
"""
MODEL_CMD = r"""
K=$(cat ~/llm/a30.key 2>/dev/null); U=@@MODEL_URL@@
get() { curl -s -m 3 -w '\n@@code %{http_code}' -H "Authorization: Bearer $K" "$U/$1"; echo; }
echo @@health; get health
echo @@props; get props
echo @@slots; get slots
echo @@unit; systemctl --user show --timestamp=unix a30-model.service -p ActiveState,SubState,Result,MainPID,ActiveEnterTimestamp,InactiveEnterTimestamp
echo @@now; date +%s
echo @@cmdline; P=$(systemctl --user show a30-model.service -p MainPID --value); [ "$P" != 0 ] && tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null; echo
echo @@script; sed -n '/exec /,$p' ~/llm/serve-model.sh
echo @@size; stat -c %s @@MODEL_FILE@@
echo @@log; tail -n 60 ~/llm/logs/llama-server.log | { if [ -n "$K" ]; then grep -v -F -- "$K"; else cat; fi; }
""".replace("@@MODEL_URL@@", MODEL_URL).replace("@@MODEL_FILE@@", MODEL_FILE)

# GPU history for agents: one nvidia-smi row every SAMPLE_SECONDS, kept for a day in memory and in a CSV.
SAMPLE_FIELDS = ["util", "mem_used", "mem_total", "temp", "mem_temp", "power", "clock", "clock_max", "reasons_mask"]
SAMPLE_CMD = ("nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,temperature.memory,"
              "power.draw,clocks.gr,clocks.max.gr,clocks_event_reasons.active --format=csv,noheader,nounits")
ON_BOX = shutil.which("nvidia-smi") is not None  # off the box each sample is an Open Terminal call, so go slower
SAMPLE_SECONDS = 5 if ON_BOX else 30
HISTORY_FILE = Path(os.environ.get("A30_CONSOLE_HISTORY", HERE / "gpu-history.csv"))
history: deque[list] = deque(maxlen=24 * 3600 // SAMPLE_SECONDS)  # rows of [ts, *SAMPLE_FIELDS]
THROTTLE_BITS = {0x4: "SW Power Cap", 0x8: "HW Slowdown", 0x20: "SW Thermal Slowdown",
                 0x40: "HW Thermal Slowdown", 0x80: "HW Power Brake Slowdown"}
AGENT_INDEX = """\
# A30 GPU metrics for agents. Plain HTTP GET, JSON replies, no key. Tailnet only.
# Base: http://{host}
#
# GET /api/clock    current GPU clock in MHz, its maximum, percent of maximum, active throttle reasons
# GET /api/temp     current GPU core and memory temperature in C
# GET /api/metrics  latest full sample: util %, VRAM MiB, temps C, power W, clock MHz, throttle reasons
# GET /api/metrics/history?minutes=60&step=60&fields=temp,clock&format=json
#       samples every {interval} s, kept {hours} h. minutes: window back from now (default 60).
#       step: bucket seconds, numeric fields averaged, reasons_mask OR-ed (default: raw samples).
#       fields: any of {fields} (default all). format: json (default) or csv.
# GET /api/gpu?minutes=60&step=0
#       the console's full GPU payload: thermal limits, throttle counters, processes, plus `history`
#       (rows of every field over the last `minutes`, bucketed to about 150 points unless `step` is given).
#       A history cell is null where that reading was not recorded.
# GET /api/model    llama-server health, model, context, slots and systemd unit
#
# Examples:
#   curl -s http://{host}/api/clock
#   curl -s "http://{host}/api/metrics/history?minutes=30&step=60&fields=temp,clock,power"
User-agent: *
Allow: /api/
Disallow: /api/term
"""

log = logging.getLogger("a30")
state = {"key": None, "session": None}
cache: dict[str, tuple[float, dict]] = {}
# First time this server saw the GPU with 0% util and no processes, reset after a gap in samples.
quiet = {"since": None, "seen": 0.0}
locks = {"gpu": asyncio.Lock(), "model": asyncio.Lock()}


class Unavailable(Exception):
    """Raised when the tunnel, the box or Open Terminal cannot be reached."""


async def load_key() -> str:
    """Read the Open Terminal key from the box into memory.

    Returns:
        The key string.

    Raises:
        Unavailable: If ssh fails or the file is empty.
    """
    if state["key"]:
        return state["key"]
    if KEY_FILE:
        try:
            key = Path(KEY_FILE).read_text().strip().split("=", 1)[1]
        except (OSError, IndexError) as e:
            raise Unavailable(f"Could not read the Open Terminal key from {KEY_FILE}.") from e
        state["key"] = key
        return key
    proc = await asyncio.create_subprocess_exec(
        *SSH, "cut -d= -f2 ~/llm/open-terminal.env",
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    key = out.decode().strip()
    if proc.returncode or not key:
        raise Unavailable(f"Could not read the Open Terminal key over ssh {SSH_HOST}.")
    state["key"] = key
    log.info("Open Terminal key loaded (%d chars)", len(key))
    return key


def scrub(text: str) -> str:
    """Remove the Open Terminal key from text before it leaves the server.

    Args:
        text: Any string headed to the browser or log.

    Returns:
        The text with the key replaced.
    """
    return text.replace(state["key"], "[redacted]") if state["key"] else text


async def execute(command: str) -> str:
    """Run a shell command on the box through Open Terminal.

    Args:
        command: Shell command to run as the Open Terminal user.

    Returns:
        Combined output with CRLF normalised.

    Raises:
        Unavailable: If the tunnel or Open Terminal does not answer.
    """
    key = await load_key()
    try:
        async with state["session"].post(
            f"{OT}/execute", params={"wait": "10"},
            json={"command": command, **({"cwd": REMOTE_CWD} if REMOTE_CWD else {})},
            headers={"Authorization": f"Bearer {key}"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as r:
            if r.status == 401:
                state["key"] = None
                raise Unavailable("Open Terminal rejected the key (401). It will be re-read on the next poll.")
            if r.status != 200:
                raise Unavailable(f"Open Terminal returned HTTP {r.status}.")
            body = await r.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise Unavailable(
            f"Open Terminal at {OT} is unreachable. Run ./run.sh to recreate the tunnel."
        ) from e
    out = body.get("output", "")
    if isinstance(out, list):
        out = "".join(c.get("data", "") for c in out if isinstance(c, dict))
    return scrub(out.replace("\r\n", "\n"))


def sections(text: str) -> dict[str, str]:
    """Split batched output on `@@name` marker lines.

    Args:
        text: Output containing `@@name` lines.

    Returns:
        Mapping of section name to its body.
    """
    parts, name = {}, None
    for line in text.split("\n"):
        if line.startswith("@@") and " " not in line:
            name = line[2:]
            parts[name] = []
        elif name:
            parts[name].append(line)
    return {k: "\n".join(v).strip() for k, v in parts.items()}


def num(s: str):
    """Parse an nvidia-smi field as a number, or None for N/A."""
    try:
        return float(s) if "." in s else int(s, 0)
    except ValueError:
        return None


def parse_gpu(text: str) -> dict:
    """Turn the batched nvidia-smi output into the GPU payload.

    Args:
        text: Output of GPU_CMD.

    Returns:
        Dict with current readings, event reasons, thermal limits and processes.
    """
    s = sections(text)
    row = [c.strip() for c in s.get("gpu", "").split(",")]
    if len(row) != len(GPU_FIELDS):
        raise Unavailable("nvidia-smi did not return GPU data: " + (s.get("gpu") or text)[:200])
    gpu = dict(zip(GPU_FIELDS, row))
    for k in GPU_FIELDS[1:]:
        gpu[k] = num(gpu[k])
    reasons, counters, limits, block = [], {}, {}, None
    for line in s.get("q", "").split("\n"):
        stripped = line.strip()
        if stripped in ("Clocks Event Reasons", "Clocks Event Reasons Counters", "Temperature"):
            block = stripped
            continue
        if ":" not in stripped:
            continue
        k, v = (x.strip() for x in stripped.split(":", 1))
        if block == "Clocks Event Reasons" and v in ("Active", "Not Active"):
            reasons.append({"name": k, "active": v == "Active"})
        elif block == "Clocks Event Reasons Counters" and v.endswith(" us"):
            counters[k] = int(v[:-3]) / 1e6
        elif block == "Temperature" and v.endswith(" C"):
            limits[k] = int(v[:-2])
    apps = []
    for line in s.get("apps", "").split("\n"):
        f = [c.strip() for c in line.split(",")]
        if len(f) == 3:
            apps.append({"pid": num(f[0]), "name": f[1], "mem": num(f[2])})
    throttle = [r["name"] for r in reasons if r["active"] and r["name"] != "Idle"]
    now = time.time()
    if gpu["util"] != 0 or apps:
        quiet["since"] = None
    elif quiet["since"] is None or now - quiet["seen"] > 30:
        quiet["since"] = now
    quiet["seen"] = now
    return {
        **gpu,
        "reasons": reasons,
        "throttle": throttle,
        "counters_s": counters,
        "limits": {
            "max_operating": limits.get("GPU Max Operating Temp"),
            "slowdown": limits.get("GPU Slowdown Temp"),
            "shutdown": limits.get("GPU Shutdown Temp"),
            "mem_max_operating": limits.get("Memory Max Operating Temp"),
        },
        "apps": apps,
        "idle_since": quiet["since"],
    }


def http_json(body: str):
    """Split a `get` section into (status code, parsed JSON or None)."""
    m = re.search(r"\n?@@code (\d+)$", body)
    code = int(m.group(1)) if m else 0
    raw = body[: m.start()] if m else body
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, None


def parse_model(text: str) -> dict:
    """Turn the batched model-side output into the model payload.

    Args:
        text: Output of MODEL_CMD.

    Returns:
        Dict with health, props, slots, unit state, serve flags and log tail.
    """
    s = sections(text)
    hcode, health = http_json(s.get("health", ""))
    _, props = http_json(s.get("props", ""))
    _, slots = http_json(s.get("slots", ""))
    unit = dict(l.split("=", 1) for l in s.get("unit", "").split("\n") if "=" in l)
    props = props or {}
    cmdline = s.get("cmdline", "").strip()
    flags = cmdline or s.get("script", "")
    flags = re.sub(r"(--api-key)(\s+)\S+", r"\1\2[redacted]", flags)
    slot_list = [
        {"id": x.get("id"), "busy": bool(x.get("is_processing")), "n_ctx": x.get("n_ctx")}
        for x in (slots if isinstance(slots, list) else [])
    ]
    return {
        "reachable": hcode != 0,
        "health_code": hcode,
        "health": (health or {}).get("status") if isinstance(health, dict) else None,
        "alias": props.get("model_alias"),
        "model_path": props.get("model_path") or "~/llm/models/Inkling-2-Mini-UD-Q4_K_M.gguf",
        "model_bytes": num(s.get("size", "")) if s.get("size") else None,
        "n_ctx": (props.get("default_generation_settings") or {}).get("n_ctx"),
        "total_slots": props.get("total_slots"),
        "build": props.get("build_info"),
        "slots": slot_list,
        "unit": {
            "name": "a30-model.service",
            "active": unit.get("ActiveState"),
            "sub": unit.get("SubState"),
            "result": unit.get("Result"),
            "pid": num(unit.get("MainPID", "")) if unit.get("MainPID") else None,
            "since": num(unit.get(
                "ActiveEnterTimestamp" if unit.get("ActiveState") == "active" else "InactiveEnterTimestamp", ""
            ).lstrip("@")),
        },
        "now": num(s.get("now", "")),
        "flags": flags.strip(),
        "flags_source": "running process" if cmdline else "~/llm/serve-model.sh",
        "log": s.get("log", ""),
    }


async def cached(name: str, command: str, parse) -> web.Response:
    """Serve one API payload, sharing a single box call across tabs.

    Args:
        name: Cache slot name.
        command: Batched shell command to run on the box.
        parse: Function turning command output into the payload.

    Returns:
        JSON response, with status 502 and an `error` field when unavailable.
    """
    async with locks[name]:
        hit = cache.get(name)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return web.json_response(hit[1][0], status=hit[1][1])
        try:
            payload, status = parse(await execute(command)), 200
        except Unavailable as e:
            payload, status = {"error": scrub(str(e))}, 502
            log.warning("%s: %s", name, payload["error"])
        payload["fetched_at"] = time.time()
        cache[name] = (time.monotonic(), (payload, status))
        return web.json_response(payload, status=status)


async def api_gpu(request: web.Request) -> web.Response:
    """GET /api/gpu: the live GPU payload plus `history` for the last `minutes` (default 60)."""
    try:
        minutes = min(float(request.query.get("minutes", 60)), history.maxlen * SAMPLE_SECONDS / 60)
        step = int(request.query.get("step", 0)) or max(SAMPLE_SECONDS, round(minutes * 60 / 150))
    except ValueError:
        raise web.HTTPBadRequest(text="minutes and step are numbers")
    response = await cached("gpu", GPU_CMD, parse_gpu)
    payload = json.loads(response.text)
    payload["history"] = {
        "minutes": minutes, "interval_s": max(step, SAMPLE_SECONDS), "fields": ["ts", *SAMPLE_FIELDS],
        "rows": history_rows(minutes, step, range(1, len(SAMPLE_FIELDS) + 1))}
    return web.json_response(payload, status=response.status)


async def api_model(_: web.Request) -> web.Response:
    """GET /api/model."""
    return await cached("model", MODEL_CMD, parse_model)


async def api_term(request: web.Request) -> web.WebSocketResponse:
    """Proxy a browser WebSocket to a new Open Terminal PTY session.

    Creates a session with POST /api/terminals, attaches to its WebSocket with
    first-message auth, relays binary keystrokes/output and text control frames,
    and deletes the session when either side closes.

    Args:
        request: The incoming WebSocket upgrade request.

    Returns:
        The closed browser WebSocket.
    """
    browser = web.WebSocketResponse(heartbeat=30)
    await browser.prepare(request)
    http = state["session"]
    sid = None
    try:
        key = await load_key()
        auth = {"Authorization": f"Bearer {key}"}
        async with http.post(f"{OT}/api/terminals", headers=auth) as r:
            body = await r.json(content_type=None)
            if r.status != 200:
                raise Unavailable(f"Open Terminal refused a new terminal: HTTP {r.status} {body.get('error', '')}")
            sid = body["id"]
        log.info("terminal %s opened", sid)
        async with http.ws_connect(f"{OT.replace('http', 'ws')}/api/terminals/{sid}") as box:
            await box.send_json({"type": "auth", "token": key})

            async def to_box():
                async for m in browser:
                    if m.type == aiohttp.WSMsgType.BINARY:
                        await box.send_bytes(m.data)
                    elif m.type == aiohttp.WSMsgType.TEXT:
                        msg = json.loads(m.data)
                        if msg.get("type") == "resize":
                            await box.send_json({"type": "resize", "cols": int(msg["cols"]), "rows": int(msg["rows"])})
                        elif msg.get("type") == "input":
                            await box.send_bytes(str(msg["data"]).encode())

            async def to_browser():
                async for m in box:
                    if m.type == aiohttp.WSMsgType.BINARY:
                        await browser.send_bytes(m.data)
                    elif m.type == aiohttp.WSMsgType.TEXT:
                        await browser.send_str(scrub(m.data))
                if box.close_code and box.close_code >= 4000:
                    await browser.send_str(json.dumps({"type": "error", "error": f"Terminal closed: {box.close_code}"}))

            tasks = [asyncio.create_task(to_box()), asyncio.create_task(to_browser())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in tasks:
                t.cancel()
    except (Unavailable, aiohttp.ClientError, asyncio.TimeoutError) as e:
        msg = str(e) if isinstance(e, Unavailable) else f"Open Terminal at {OT} is unreachable. Run ./run.sh."
        if not browser.closed:
            await browser.send_str(json.dumps({"type": "error", "error": scrub(msg)}))
    finally:
        if sid:
            try:
                async with http.delete(f"{OT}/api/terminals/{sid}", headers={"Authorization": f"Bearer {state['key']}"}):
                    pass
                log.info("terminal %s closed", sid)
            except aiohttp.ClientError:
                log.warning("terminal %s could not be deleted", sid)
        await browser.close()
    return browser


@web.middleware
async def guard(request: web.Request, handler):
    """Refuse browsers on other sites, and answer CORS for the allowed ones.

    The terminal socket is a shell on the box, so a page from any other origin (or a
    rebound hostname) must not reach it. Requests with no Origin come from local tools.
    """
    origin = request.headers.get("Origin")
    if request.host not in HOSTS or (origin and origin not in ORIGINS):
        log.warning("refused %s %s host=%s origin=%s", request.method, request.path, request.host, origin)
        raise web.HTTPForbidden(text="origin not allowed")
    if is_public(request) and request.path == "/api/term" and not signed_in(request):
        raise web.HTTPUnauthorized(text="the terminal needs a sign-in on the public link")
    cors = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin else {}
    if request.method == "OPTIONS":
        return web.Response(status=204, headers=cors | {
            "Access-Control-Allow-Methods": "GET", "Access-Control-Allow-Private-Network": "true"})
    response = await handler(request)
    if not response.prepared:
        response.headers.update(cors)
    return response


def is_public(request: web.Request) -> bool:
    """Whether the request arrived on the public listener, read from the socket it came in on."""
    sock = request.transport.get_extra_info("sockname") if request.transport else None
    return bool(PUBLIC_PORT) and bool(sock) and sock[1] == PUBLIC_PORT


def password() -> str | None:
    """The public sign-in password, or None when none of at least MIN_PASSWORD_CHARS is set."""
    try:
        value = Path(PASSWORD_FILE).read_text().strip() if PASSWORD_FILE else ""
    except OSError:
        return None
    return value if len(value) >= MIN_PASSWORD_CHARS else None


def session_token(expiry: int, secret: str) -> str:
    """A session cookie value: its expiry, signed with a key derived from the password."""
    key = hashlib.sha256(("a30-console-session:" + secret).encode()).digest()
    return f"{expiry}.{hmac.new(key, str(expiry).encode(), 'sha256').hexdigest()}"


def signed_in(request: web.Request) -> bool:
    """Whether the request carries an unexpired session cookie signed with the current password."""
    secret, cookie = password(), request.cookies.get("a30s", "")
    expiry = cookie.partition(".")[0]
    return bool(secret and expiry.isdigit() and int(expiry) > time.time()
                and hmac.compare_digest(cookie, session_token(int(expiry), secret)))


LOGIN_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>A30 Console sign-in</title>
<style>body{{font:16px system-ui,sans-serif;background:#0d100f;color:#e1e6e3;display:grid;place-items:center;min-height:100vh;margin:0}}
form{{display:grid;gap:12px;width:min(320px,90vw)}}input,button{{font:inherit;padding:10px;border-radius:4px;border:1px solid #252b29}}
input{{background:#141817;color:inherit}}button{{background:#52b6b8;color:#0d100f;font-weight:600;cursor:pointer}}p{{margin:0;color:#f06a5c}}</style>
<form method="post" action="/login"><h1 style="font-size:18px;margin:0">A30 Console</h1>
<label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" autofocus required>
<button>Sign in</button><p role="alert">{error}</p></form></html>"""


async def login(request: web.Request) -> web.Response:
    """GET and POST /login: the sign-in form for the public listener."""
    if not is_public(request):
        raise web.HTTPFound("/")

    def page(error: str = "", status: int = 200) -> web.Response:
        return web.Response(text=LOGIN_PAGE.format(error=html.escape(error)), content_type="text/html", status=status,
                            headers={"Cache-Control": "no-store"})

    secret = password()
    if not secret:
        return page("Public sign-in is not set up on this box.", 503)
    if request.method == "GET":
        return page()
    now = time.time()
    if len(login_failures) == MAX_LOGIN_FAILURES and now - login_failures[0] < LOGIN_WINDOW_S:
        return page("Too many attempts. Wait five minutes and try again.", 429)
    form = await request.post()
    if not hmac.compare_digest(str(form.get("password", "")).encode(), secret.encode()):
        login_failures.append(now)
        log.warning("public sign-in failed")
        return page("Wrong password.", 401)
    log.info("public sign-in succeeded")
    response = web.HTTPFound("/")
    response.set_cookie("a30s", session_token(int(now) + SESSION_SECONDS, secret), max_age=SESSION_SECONDS,
                        httponly=True, secure=True, samesite="Strict")
    return response


async def api_session(request: web.Request) -> web.Response:
    """GET /api/session: whether this is the public link, and whether the terminal is open to the caller."""
    public = is_public(request)
    return web.json_response({"public": public, "terminal": not public or signed_in(request),
                              "sign_in": public and password() is not None})


def throttle_names(mask: int) -> list[str]:
    """Names of the throttle reasons set in a clocks_event_reasons mask."""
    return [name for bit, name in THROTTLE_BITS.items() if int(mask) & bit]


async def take_sample() -> list:
    """Read one GPU row, straight from nvidia-smi on the box or through Open Terminal elsewhere.

    Returns:
        [unix seconds, *SAMPLE_FIELDS values].

    Raises:
        Unavailable: nvidia-smi could not be reached or returned something else.
    """
    if ON_BOX:
        proc = await asyncio.create_subprocess_shell(
            SAMPLE_CMD, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out = (await asyncio.wait_for(proc.communicate(), 10))[0].decode()
    else:
        out = await execute(SAMPLE_CMD)
    cells = [c.strip() for c in (out.strip().splitlines() or [""])[-1].split(",")]
    try:
        if len(cells) != len(SAMPLE_FIELDS):
            raise ValueError
        return [round(time.time()), *(int(c, 16) if c.startswith("0x") else float(c) for c in cells)]
    except ValueError:
        raise Unavailable("nvidia-smi did not return a GPU sample: " + out[:120]) from None


def csv_line(row: list) -> str:
    """One history row as a CSV line; a reading that was not recorded is an empty cell."""
    return ",".join("" if v is None else str(v) for v in row) + "\n"


def load_history() -> None:
    """Refill the in-memory history from the CSV, then rewrite the CSV with only what was kept.

    Empty cells load as None: rows entered by hand from spot readings carry only some fields.
    """
    cutoff = time.time() - history.maxlen * SAMPLE_SECONDS
    try:
        for line in HISTORY_FILE.read_text().splitlines():
            cells = line.split(",")
            if len(cells) != len(SAMPLE_FIELDS) + 1 or not cells[0]:
                continue
            row = [None if c == "" else float(c) for c in cells]
            if row[0] >= cutoff:
                history.append([int(row[0]), *row[1:-1], None if row[-1] is None else int(row[-1])])
    except (OSError, ValueError) as e:
        log.info("no GPU history loaded from %s (%s)", HISTORY_FILE, type(e).__name__)
    HISTORY_FILE.write_text("".join(csv_line(r) for r in history))


async def sampler() -> None:
    """Append a GPU sample to the history and its CSV every SAMPLE_SECONDS, forever."""
    load_history()
    failing, written = False, len(history)
    while True:
        try:
            row = await take_sample()
            history.append(row)
            if written >= 2 * history.maxlen:  # keep the CSV to at most two days of rows
                HISTORY_FILE.write_text("".join(csv_line(r) for r in history))
                written = len(history)
            else:
                with HISTORY_FILE.open("a") as f:
                    f.write(csv_line(row))
                written += 1
            failing = False
        except (Unavailable, OSError, asyncio.TimeoutError) as e:
            if not failing:
                log.warning("GPU sampling failed: %s", scrub(str(e)) or type(e).__name__)
            failing = True
        await asyncio.sleep(SAMPLE_SECONDS)


def latest() -> dict:
    """The newest sample as a dict with its age and decoded throttle reasons.

    Raises:
        web.HTTPServiceUnavailable: no sample has been taken yet.
    """
    if not history:
        raise web.HTTPServiceUnavailable(text='{"error": "no GPU sample yet"}', content_type="application/json")
    row = dict(zip(["ts", *SAMPLE_FIELDS], history[-1]))
    return {**row, "age_s": round(time.time() - row["ts"], 1), "throttle": throttle_names(row["reasons_mask"])}


async def api_metrics(_: web.Request) -> web.Response:
    """GET /api/metrics: the latest full sample."""
    return web.json_response(latest())


async def api_clock(_: web.Request) -> web.Response:
    """GET /api/clock: current clock against its maximum, and whether it is being throttled."""
    m = latest()
    return web.json_response({
        "ts": m["ts"], "age_s": m["age_s"], "clock_mhz": m["clock"], "clock_max_mhz": m["clock_max"],
        "clock_pct": round(100 * m["clock"] / m["clock_max"], 1) if m["clock_max"] else None,
        "throttled": bool(m["throttle"]), "throttle": m["throttle"]})


async def api_temp(_: web.Request) -> web.Response:
    """GET /api/temp: current core and memory temperature."""
    m = latest()
    return web.json_response({"ts": m["ts"], "age_s": m["age_s"], "gpu_c": m["temp"], "mem_c": m["mem_temp"]})


async def api_history(request: web.Request) -> web.Response:
    """GET /api/metrics/history: samples from the last `minutes`, optionally bucketed by `step` seconds."""
    q = request.query
    try:
        minutes, step = float(q.get("minutes", 60)), int(q.get("step", 0))
        fields = [f for f in q.get("fields", ",".join(SAMPLE_FIELDS)).split(",") if f]
        cols = [SAMPLE_FIELDS.index(f) + 1 for f in fields]
    except ValueError:
        raise web.HTTPBadRequest(text=f"minutes and step are numbers; fields are any of {','.join(SAMPLE_FIELDS)}")
    out = history_rows(minutes, step, cols)
    if q.get("format") == "csv":
        return web.Response(text=",".join(["ts", *fields]) + "\n" + "".join(csv_line(r) for r in out),
                            content_type="text/csv")
    return web.json_response({"interval_s": max(step, SAMPLE_SECONDS), "fields": ["ts", *fields], "rows": out})


def history_rows(minutes: float, step: int, cols) -> list[list]:
    """History rows for the last `minutes`, bucketed by `step` seconds when it exceeds the sample interval.

    Args:
        minutes: Window back from now.
        step: Bucket width in seconds; numeric fields are averaged and reasons_mask is OR-ed.
        cols: Row indexes to keep after the timestamp.

    Returns:
        Rows of [ts, *selected fields]; a cell is None where no reading was recorded.
    """
    since = time.time() - minutes * 60
    rows = [r for r in history if r[0] >= since]
    if step > SAMPLE_SECONDS:
        buckets: dict[int, list] = {}
        for r in rows:
            buckets.setdefault(r[0] // step * step, []).append(r)
        rows = [[ts, *(_mean(x[i] for x in b) for i in range(1, len(SAMPLE_FIELDS))), _or(x[-1] for x in b)]
                for ts, b in sorted(buckets.items())]
    return [[r[0], *(r[i] for i in cols)] for r in rows]


def _mean(values):
    """Mean of the recorded values to one decimal, or None when none were recorded."""
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def _or(masks):
    """Bitwise OR of the recorded masks, or None when none were recorded."""
    masks = [int(m) for m in masks if m is not None]
    if not masks:
        return None
    out = 0
    for m in masks:
        out |= m
    return out


async def agent_index(request: web.Request) -> web.Response:
    """GET /robots.txt, /llms.txt and /api: the endpoint list for agents, as plain text."""
    return web.Response(text=AGENT_INDEX.format(
        host=request.host, interval=SAMPLE_SECONDS, hours=history.maxlen * SAMPLE_SECONDS // 3600,
        fields=",".join(SAMPLE_FIELDS)))


async def history_js(_: web.Request) -> web.FileResponse:
    """GET /history.js serves the history chart module."""
    return web.FileResponse(HERE / "history.js", headers={"Cache-Control": "no-store"})


async def index(_: web.Request) -> web.FileResponse:
    """GET / serves the single page."""
    return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-store"})


async def on_startup(app: web.Application) -> None:
    """Open the shared HTTP session and try to load the key."""
    state["session"] = aiohttp.ClientSession()
    try:
        await load_key()
    except Unavailable as e:
        log.warning("%s Will retry on demand.", e)
    state["sampler"] = asyncio.create_task(sampler())


async def on_cleanup(app: web.Application) -> None:
    """Close the shared HTTP session."""
    state["sampler"].cancel()
    await state["session"].close()


def main() -> None:
    """Start the server on HOST:9310."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    app = web.Application(middlewares=[guard])
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    app.add_routes([
        web.get("/", index),
        web.get("/history.js", history_js),
        web.get("/api/session", api_session),
        web.get("/login", login),
        web.post("/login", login),
        web.get("/api/gpu", api_gpu),
        web.get("/api/model", api_model),
        web.get("/api/term", api_term),
        web.get("/api/metrics", api_metrics),
        web.get("/api/metrics/history", api_history),
        web.get("/api/clock", api_clock),
        web.get("/api/temp", api_temp),
        *(web.get(path, agent_index) for path in ("/robots.txt", "/llms.txt", "/api")),
        web.options("/api/{name}", lambda _: web.Response(status=204)),
    ])
    asyncio.run(serve(app))


async def serve(app: web.Application) -> None:
    """Listen on HOST:PORT, and on loopback PUBLIC_PORT for the Funnel when it is configured."""
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, HOST, PORT).start()
        if PUBLIC_PORT:
            await web.TCPSite(runner, "127.0.0.1", PUBLIC_PORT).start()
            log.info("public listener on 127.0.0.1:%d, sign-in %s", PUBLIC_PORT, "ready" if password() else "NOT set up")
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    main()
