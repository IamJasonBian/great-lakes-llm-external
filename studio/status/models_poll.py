"""Print one snapshot of the great-lakes model stack (models, queue, Qwen process, services)."""
import json
import os
import subprocess
import urllib.request


def get(url):
    try:
        return json.load(urllib.request.urlopen(url, timeout=5))
    except Exception as e:
        return {"_err": type(e).__name__}


m = get("http://127.0.0.1:8080/v1/models")
q = get("http://127.0.0.1:8080/dispatch/status")
s = get("http://127.0.0.1:9300/api/status")
print("MODELS (dispatcher :8080)")
for x in m.get("data", []):
    print("  ✓ %-34s %s" % (x["id"], "[local GPU]" if x["id"].startswith("mlx") else "[claude -p]"))
if "_err" in m:
    print("  ✗ dispatcher unreachable:", m["_err"])
r = q.get("running")
print("\nQUEUE")
print("  running:", "%s for %ss" % (r["lane"], r["secs"]) if r else "idle")
print("  queued :", q.get("queued"), " served:", q.get("served"), " avg wait s:", q.get("avg_wait_s"))
rss = subprocess.run("ps -o rss= -p $(pgrep -f mlx_server_capped | head -1)", shell=True,
                     capture_output=True, text=True).stdout.strip()
print("\nQWEN SERVER")
print("  rss:", "%.1f GB" % (int(rss) / 1e6) if rss else "NOT RUNNING",
      " restarts:", s.get("restarts"), " prefill:", s.get("prefill") or "-")
def bar(v, mx, w=30):
    n = round((v or 0) / mx * w)
    return "█" * n + "·" * (w - n)


gpu, used, total, free = s.get("gpu") or 0, s.get("mem_used_gb") or 0, s.get("mem_total_gb") or 1, s.get("mem_free_pct") or 0
print("  GPU   %s %5.1f%%" % (bar(gpu, 100), gpu))
print("  MEM   %s %5.1f/%sG" % (bar(used, total), used, total))
print("  FREE  %s %5d%%" % (bar(free, 100), free))
import re
hist = subprocess.run(["tail", "-n", "120", os.path.expanduser("~/llm/logs/health.log")],
                      capture_output=True, text=True).stdout.splitlines()
pts = [re.search(r"gpu=(\d+)%.*mem=([\d.]+)/", l) for l in hist]
pts = [(int(m[1]), float(m[2])) for m in pts if m][::2]
spark = " ▁▂▃▄▅▆▇█"
print("  last 30m  gpu " + "".join(spark[min(8, g * 8 // 100)] for g, _ in pts))
print("            mem " + "".join(spark[min(8, int(m / total * 8))] for _, m in pts))
log = os.path.expanduser("~/llm/logs/mlx-server.log")
last = subprocess.run(["tail", "-n", "300", log], capture_output=True, text=True).stdout.splitlines()
hits = [l for l in last if "POST" in l][-2:]
for l in hits:
    print("  req :", l[-90:])
print("\nSERVICES")
for x in s.get("services", []):
    print("  ", "✓" if x["code"] == 200 and x["proc"] else "!" if x["code"] == "SOON" else "✗", x["name"],
          "" if x["code"] == 200 else x["code"])
