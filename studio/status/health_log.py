"""Append one health line every 15 s to ~/llm/logs/health.log (from the :9300 status API)."""
import json
import os
import time
import urllib.request

LOG = os.path.expanduser("~/llm/logs/health.log")


def get(url):
    return json.load(urllib.request.urlopen(url, timeout=10))


def line():
    now = time.strftime("%F %T")
    try:
        d = get("http://127.0.0.1:9300/api/status")
    except Exception as e:
        return f"{now} HEALTH status page unreachable: {type(e).__name__}"
    try:
        q = get("http://127.0.0.1:8080/dispatch/status")
    except Exception:
        q = {"running": None, "queued": {"hermes": "?", "webui": "?"}}
    bad = [s["name"].split(" (")[0] for s in d["services"] if s["code"] != 200 or not s["proc"]]
    state = "DOWN: " + ",".join(bad) if bad else "OK"
    run = q["running"]
    running = "%s(%ds)" % (run["lane"], run["secs"]) if run else "idle"
    prefill = d["prefill"].split(": ")[-1] if d["prefill"] else "-"
    return (f"{now} HEALTH {state} cpu={d['cpu']:.0f}% gpu={d['gpu']}% "
            f"mem={d['mem_used_gb']}/{d['mem_total_gb']}G free={d['mem_free_pct']}% load={d['load'][0]} "
            f"restarts={d['restarts']} running={running} "
            f"queued=h{q['queued']['hermes']}/w{q['queued']['webui']} prefill={prefill}")


while True:
    with open(LOG, "a") as f:
        f.write(line() + "\n")
    time.sleep(15)
