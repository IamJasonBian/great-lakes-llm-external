#!/usr/bin/python3
"""Install the studio services as boot-time LaunchDaemons running as the invoking user, then cut over live.

Run from a checkout: sudo /usr/bin/python3 studio/ops/boot-services-install.py
Survives reboots, logouts and console user switches. Rollback: same command with --uninstall
"""
import os, plistlib, pwd, subprocess, sys, time

U = os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name
H = pwd.getpwnam(U).pw_dir
LLM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the studio/ directory of this checkout
LOGS = os.environ.get("LLM_LOGS", f"{H}/llm/logs")
ENV = {"HOME": H, "USER": U, "LOGNAME": U, "SHELL": "/bin/zsh", "LANG": "en_US.UTF-8", "LLM_LOGS": LOGS,
       "PATH": f"{H}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
# name, workdir, argv, port (or None), pkill patterns of the hand-started copies (loop first, then children)
SERVICES = [
    ("health-log",  LLM, ["/bin/zsh", f"{LLM}/status/serve-health-log.sh"], None, [r"serve-health-log\.sh", r"status/health_log\.py"]),
    ("status",      f"{LLM}/status", ["/usr/bin/python3", f"{LLM}/status/status.py"], 9300, [r"status/status\.py"]),
    ("browse-tool", LLM, ["/bin/zsh", f"{LLM}/tools/serve-browse-tool.sh"], 8093, [r"serve-browse-tool\.sh", r"tools/browse_tool\.py"]),
    ("claude-tool", LLM, ["/bin/zsh", f"{LLM}/claude/serve-claude-tool.sh"], 8092, [r"serve-claude-tool\.sh", r"claude/claude_tool\.py"]),
    ("model",       LLM, ["/bin/zsh", f"{LLM}/model/serve-model.sh"],       8090, [r"serve-model\.sh", r"mlx_server_capped\.py"]),
    ("dispatch",    LLM, ["/bin/zsh", f"{LLM}/dispatch/serve-dispatch.sh"], 8080, [r"serve-dispatch\.sh", r"dispatch/dispatch\.py"]),
    ("webui",       LLM, ["/bin/zsh", f"{LLM}/model/serve-webui.sh"],       3000, [r"open-webui serve"]),
    ("claude",      LLM, ["/bin/zsh", f"{LLM}/claude/serve-claude.sh"],     8091, [r"serve-claude\.sh", r"claude/claude_wrapper\.py"]),
]

def sh(*a, **k): return subprocess.run(a, capture_output=True, text=True, **k)
def label(n): return f"com.greatlakes.{n}"
def path(n): return f"/Library/LaunchDaemons/{label(n)}.plist"

def write(n, d):
    with open(path(n), "wb") as f: plistlib.dump(d, f)
    os.chown(path(n), 0, 0); os.chmod(path(n), 0o644)

def base(n, wd, argv):
    return {"Label": label(n), "ProgramArguments": argv, "WorkingDirectory": wd, "UserName": U, "GroupName": "staff",
            "EnvironmentVariables": ENV, "ProcessType": "Interactive",
            "StandardOutPath": f"{LOGS}/launchd-{n}.log", "StandardErrorPath": f"{LOGS}/launchd-{n}.log",
            "SoftResourceLimits": {"NumberOfFiles": 65536}, "HardResourceLimits": {"NumberOfFiles": 65536}}

def listening(port): return bool(port) and sh("lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN").stdout.strip() != ""

def wait_idle_8091(limit=600):
    for i in range(limit // 5):
        if "ESTABLISHED" not in sh("lsof", "-nP", "-iTCP:8091", "-sTCP:ESTABLISHED").stdout: return
        if i % 6 == 0: print("   :8091 busy (Claude Code request in flight), waiting...")
        time.sleep(5)
    print("   :8091 still busy after 10 min, cutting over anyway")

def cutover(n, wd, argv, port, pats):
    write(n, {**base(n, wd, argv), "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10})
    if n == "claude": wait_idle_8091()
    for p in pats:                                   # loops first so they cannot respawn children
        sh("pkill", "-TERM", "-u", U, "-f", p)
        time.sleep(1)
    for _ in range(30):
        if not listening(port): break
        time.sleep(1)
    else:
        for p in pats: sh("pkill", "-KILL", "-u", U, "-f", p)
        time.sleep(2)
    sh("launchctl", "bootout", f"system/{label(n)}")
    r = sh("launchctl", "bootstrap", "system", path(n))
    print(f"== {n:12s} bootstrap rc={r.returncode} {r.stderr.strip()}")

def uninstall():
    for n in [s[0] for s in SERVICES]:
        sh("launchctl", "bootout", f"system/{label(n)}")
        if os.path.exists(path(n)): os.remove(path(n))
    print("removed daemons; restart services by hand (nohup studio/*/serve-*.sh) or reboot+log in")

if __name__ == "__main__":
    if os.geteuid() != 0: sys.exit("run with sudo")
    if "--uninstall" in sys.argv: uninstall(); sys.exit()
    for s in SERVICES: cutover(*s)
    print("== waiting 60s for model load"); time.sleep(60)
    for s in SERVICES:
        st = [l.strip() for l in sh("launchctl", "print", f"system/{label(s[0])}").stdout.splitlines() if l.strip().startswith(("state =", "pid ="))]
        port = "-" if not s[3] else ("LISTEN" if listening(s[3]) else "NOT LISTENING")
        print(f"{s[0]:12s} {' '.join(st):30s} port {s[3]} {port}")
