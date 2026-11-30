"""Tiny machine-load + service-health page for the studio host. Serves 127.0.0.1:9300."""
import json, os, re, subprocess, time, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser("~")
HOSTNAME = os.environ.get("STATUS_TITLE") or os.uname().nodename.split(".")[0]
SERVICES = {
    "Local model (MLX :8090)": ("http://127.0.0.1:8090/v1/models", "mlx_server_capped"),
    "Claude Code wrapper (:8091)": ("http://127.0.0.1:8091/v1/models", "claude_wrapper.py"),
    "Dispatcher (:8080)": ("http://127.0.0.1:8080/dispatch/status", "dispatch/dispatch.py"),
    "Open WebUI (:3000)": ("http://127.0.0.1:3000/health", "open-webui serve"),
}
# PUBLIC_URL (e.g. your Tailscale Funnel address) adds a reachability row for the public link.
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
if PUBLIC_URL:
    SERVICES[f"Public link ({PUBLIC_URL.split('://')[-1]})"] = (PUBLIC_URL + "/health", "tailscaled")
# Services switched off on purpose: report "stopped", not "down", and don't count them as failures.
STOPPED = {s.strip() for s in os.environ.get("STATUS_STOPPED", "").split(",") if s.strip()}
# Claude Code login: warn on the admin panels (this page and models_poll.py) before it lapses.
CLAUDE = f"{HOME}/.local/bin/claude"
TOKEN_FILE = f"{HOME}/.claude/oauth-token"  # from `claude setup-token`; serve-claude*.sh export it if present
TOKEN_DAYS = 365        # setup-token lifetime, counted from the file's mtime
LOGIN_WARN_DAYS = 7
_login = {"at": 0, "row": None}
LOG_DIR = os.environ.get("LLM_LOGS", f"{HOME}/llm/logs")
LOGS = {"mlx": f"{LOG_DIR}/mlx-server.log", "webui": f"{LOG_DIR}/webui.log", "dispatch": f"{LOG_DIR}/dispatch.log"}


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5).stdout
    except subprocess.TimeoutExpired:
        return ""


def tail(path, n=6, skip=("Prompt processing progress", "GET /health", "GET /v1/models")):
    try:
        lines = open(path, errors="replace").read()[-20000:].splitlines()
    except OSError:
        return []
    return [l for l in lines if l.strip() and not any(s in l for s in skip)][-n:]


def mlx_dead():
    try:
        log = open(LOGS["mlx"], errors="replace").read()
    except OSError:
        return False
    since_start = log.rsplit("=== supervisor: starting server", 1)[-1]
    return "generation thread died:" in since_start


def claude_login():
    """Service row for the Claude Code login: days until it lapses (cached 5 min; `claude auth status` is slow)."""
    if _login["row"] and time.time() - _login["at"] < 300:
        return _login["row"]
    t, logged_in, left = time.time(), True, None
    if os.path.exists(TOKEN_FILE) and os.path.getsize(TOKEN_FILE) > 0:
        left = TOKEN_DAYS - (time.time() - os.path.getmtime(TOKEN_FILE)) / 86400
    else:
        try:
            st = json.loads(subprocess.run([CLAUDE, "auth", "status"], capture_output=True, text=True, timeout=15).stdout)
        except Exception:
            st = {}
        logged_in, exp = st.get("loggedIn", False), st.get("loginExpiresAt")
        if exp:
            left = (datetime.fromisoformat(exp.replace("Z", "+00:00")).timestamp() - time.time()) / 86400
    code = ("LOGGED OUT" if not logged_in else "EXPIRED" if left is not None and left <= 0
            else "SOON" if left is not None and left <= LOGIN_WARN_DAYS else 200)
    name = "Claude login" + (f" ({left:.0f}d left)" if left is not None and left > 0 else "")
    _login.update(at=time.time(), row={"name": name, "code": code, "ms": int((time.time() - t) * 1000),
                                       "proc": True, "state": "down" if code not in (200, "SOON") else "running"})
    return _login["row"]


def stats():
    total = int(sh("sysctl -n hw.memsize"))
    page = 16384
    vm = dict((k.strip(), int(v.strip(" ."))) for k, v in re.findall(r"^(.+?):\s+(\d+)\.?$", sh("vm_stat"), re.M))
    used = (vm.get("Pages active", 0) + vm.get("Pages wired down", 0) + vm.get("Pages occupied by compressor", 0)) * page
    cpu = re.search(r"CPU usage: ([\d.]+)% user, ([\d.]+)% sys", sh("top -l 1 -n 0"))
    gpu = re.search(r"\"Device Utilization %\"=(\d+)", sh("ioreg -r -d 1 -c IOAccelerator"))
    pressure = re.search(r"(\d+)%", sh("memory_pressure -Q"))
    prog = [l for l in open(LOGS["mlx"], errors="replace").read()[-4000:].splitlines() if "progress" in l][-1:] if os.path.exists(LOGS["mlx"]) else []
    svc = []
    for name, (url, proc) in SERVICES.items():
        t = time.time()
        try:
            code = urllib.request.urlopen(url, timeout=3).status
        except Exception as e:
            code = getattr(e, "code", None) or type(e).__name__
        if proc == "mlx_server_capped" and code == 200 and mlx_dead():
            code = "DEAD"  # HTTP still up but generation thread died; every completion 404s
        running = subprocess.run(["pgrep", "-f", proc], capture_output=True).returncode == 0
        state = "running" if running and code == 200 else "stopped" if name in STOPPED and not running else "down"
        svc.append({"name": name, "code": code, "ms": int((time.time() - t) * 1000), "proc": running, "state": state})
    svc.append(claude_login())
    return {
        "time": time.strftime("%H:%M:%S"),
        "load": [round(x, 2) for x in os.getloadavg()], "cores": os.cpu_count(),
        "cpu": round(float(cpu[1]) + float(cpu[2]), 1) if cpu else None,
        "gpu": int(gpu[1]) if gpu else None,
        "mem_used_gb": round(used / 1e9, 1), "mem_total_gb": round(total / 1e9, 1),
        "mem_free_pct": int(pressure[1]) if pressure else None,
        "swap": sh("sysctl -n vm.swapusage").strip(),
        "gpu_limit_mb": sh("sysctl -n iogpu.wired_limit_mb").strip(),
        "oom_count": open(LOGS["mlx"], errors="replace").read().count("thread died: [METAL]") if os.path.exists(LOGS["mlx"]) else 0,
        "restarts": open(LOGS["mlx"], errors="replace").read().count("supervisor: generation thread died") if os.path.exists(LOGS["mlx"]) else 0,
        "prefill": prog[0].split(" - ")[-1] if prog else "",
        "services": svc, "logs": {k: tail(v) for k, v in LOGS.items()},
    }


PAGE = """<!doctype html><meta charset=utf-8><title>great-lakes status</title>
<style>body{font:14px -apple-system,sans-serif;background:#111;color:#ddd;margin:24px}h1{font-size:18px}
.g{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.c{background:#1c1c1c;border-radius:8px;padding:12px}
.v{font-size:26px;font-weight:600}.k{color:#888;font-size:12px}.bar{height:6px;background:#333;border-radius:3px;margin-top:6px}
.bar i{display:block;height:100%;border-radius:3px;background:#4a9}table{width:100%;border-collapse:collapse;margin:16px 0}
td{padding:6px;border-bottom:1px solid #2a2a2a}.ok{color:#4c9}.bad{color:#e66}.warn{color:#ec4}pre{background:#1c1c1c;padding:8px;font-size:11px;
white-space:pre-wrap;max-height:160px;overflow:auto}</style>
<h1>great-lakes · %HOST% <span class=k id=t></span></h1><div class=g id=g></div><table id=s></table><div id=l></div>
<script>
const bar=p=>`<div class=bar><i style="width:${p}%;background:${p>90?"#e66":p>70?"#ec4":"#4a9"}"></i></div>`;
const card=(k,v,p)=>`<div class=c><div class=k>${k}</div><div class=v>${v}</div>${p==null?"":bar(p)}</div>`;
async function poll(){try{const d=await (await fetch("/api/status")).json();t.textContent="updated "+d.time;
g.innerHTML=card("CPU",d.cpu+"%",d.cpu)+card("GPU",d.gpu+"%",d.gpu)+card("Memory",d.mem_used_gb+" / "+d.mem_total_gb+" GB",100*d.mem_used_gb/d.mem_total_gb)
+card("Load 1/5/15 ("+d.cores+" cores)",d.load.join(" / "))+card("Mem free (pressure)",d.mem_free_pct+"%",100-d.mem_free_pct)
+card("GPU wired limit",d.gpu_limit_mb=="0"?"default ~48 GB":d.gpu_limit_mb+" MB")+card("Metal OOMs / auto-restarts",d.oom_count+" / "+d.restarts)+card("Prefill",d.prefill||"idle");
s.innerHTML="<tr><td class=k>service<td class=k>http<td class=k>latency<td class=k>process</tr>"+d.services.map(x=>`<tr><td>${x.name}<td class=${x.code==200||x.state=="stopped"?"ok":x.code=="SOON"?"warn":"bad"}>${x.code}<td>${x.ms} ms<td class=${x.state=="down"?"bad":"ok"}>${x.state}</tr>`).join("");
l.innerHTML=Object.entries(d.logs).map(([k,v])=>`<div class=k>${k}</div><pre>${v.join("\\n").replace(/</g,"&lt;")||"(empty)"}</pre>`).join("")}
catch(e){t.textContent="poll failed: "+e}}poll();setInterval(poll,3000);
</script>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body, ctype = (json.dumps(stats()), "application/json") if self.path == "/api/status" else (PAGE.replace("%HOST%", HOSTNAME), "text/html")
        self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", 9300), H).serve_forever()
