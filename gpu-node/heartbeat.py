"""Push this box's capacity to a metrics collector (the harness) every 15 s (POST /v1/metrics/samples).

The sample uses the same fields as the harness's own dispatcher samples, so the
capacity page shows this box as one more machine, plus gpu_* fields.
Config comes from the environment (see a30-heartbeat.service):
HARNESS_URL, HARNESS_KEY, and optionally HEARTBEAT_HOST, LLAMA_URL, LLAMA_KEY_FILE, LLAMA_MODEL.
"""
import json
import os
import socket
import subprocess
import time
import urllib.request

HARNESS_URL = os.environ["HARNESS_URL"].rstrip("/")
HARNESS_KEY = os.environ["HARNESS_KEY"]
HOST = os.environ.get("HEARTBEAT_HOST") or socket.gethostname()
LLAMA_URL = os.environ.get("LLAMA_URL", "http://127.0.0.1:8090")
LLAMA_KEY_FILE = os.path.expanduser(os.environ.get("LLAMA_KEY_FILE", "~/llm/a30.key"))
LLAMA_MODEL = os.environ.get("LLAMA_MODEL", "inkling-2-mini")
INTERVAL_S = 15
STARTED_AT = time.time()


def cpu_times():
    """(busy, total) jiffies since boot, from the first line of /proc/stat."""
    parts = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    idle = parts[3] + parts[4]
    return sum(parts) - idle, sum(parts)


def meminfo():
    """/proc/meminfo as {name: kB}."""
    return {k: int(v.split()[0]) for k, v in (line.split(":") for line in open("/proc/meminfo"))}


def gpu():
    """GPU utilisation, memory, temperature and power from nvidia-smi."""
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
         "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10, check=True).stdout
    util, used, total, temp, power = (float(x) for x in out.strip().splitlines()[0].split(","))
    return {"gpu_pct": util, "gpu_mem_used_gb": round(used / 1024, 2), "gpu_mem_total_gb": round(total / 1024, 2),
            "gpu_temp_c": temp, "gpu_power_w": power}


def busy_slots():
    """Slots generating right now on llama-server, or None when it is down."""
    req = urllib.request.Request(f"{LLAMA_URL}/slots",
                                 headers={"Authorization": f"Bearer {open(LLAMA_KEY_FILE).read().strip()}"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return sum(1 for s in json.load(r) if s.get("is_processing"))
    except OSError:
        return None


def sample(prev_cpu):
    busy, total = cpu_times()
    mem = meminfo()
    used_kb = mem["MemTotal"] - mem["MemAvailable"]
    g = gpu()
    slots = busy_slots()
    load1, load5, _ = os.getloadavg()
    data = {
        "host": HOST,
        "started_at": STARTED_AT,
        "cpu_pct": round(100 * (busy - prev_cpu[0]) / max(1, total - prev_cpu[1]), 1),
        "cpu_count": os.cpu_count(),
        "load_1m": round(load1, 2),
        "load_5m": round(load5, 2),
        "mem_used_gb": round(used_kb / 1e6, 2),
        "mem_total_gb": round(mem["MemTotal"] / 1e6, 2),
        "mem_pct": round(100 * used_kb / mem["MemTotal"], 1),
        "swap_used_gb": round((mem["SwapTotal"] - mem["SwapFree"]) / 1e6, 2),
        "battery_pct": None,
        "on_ac_power": None,
        # Requests waiting for the slot queue on the Studio dispatcher, which this box cannot see.
        "running_jobs": slots or 0,
        "queued_jobs": 0,
        "models_loaded": [] if slots is None else [{"model": LLAMA_MODEL, "vram_gb": g["gpu_mem_used_gb"]}],
        "model_vram_gb": 0 if slots is None else g["gpu_mem_used_gb"],
        "services": [{"name": "llama-server", "up": slots is not None, "procs": 1, "rss_gb": 0, "uptime_s": None}],
        **g,
    }
    return data, (busy, total)


def push(data):
    req = urllib.request.Request(f"{HARNESS_URL}/v1/metrics/samples", data=json.dumps(data).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {HARNESS_KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def main():
    prev = cpu_times()
    last_error = None
    while True:
        time.sleep(INTERVAL_S)
        try:
            data, prev = sample(prev)
            push(data)
            if last_error:
                print(f"{time.strftime('%F %T')} recovered", flush=True)
            last_error = None
        except Exception as e:  # keep reporting through harness restarts and network drops
            error = f"{type(e).__name__}: {e}"
            if error != last_error:  # log each distinct failure once, not every 15 s
                print(f"{time.strftime('%F %T')} push failed: {error}", flush=True)
            last_error = error


if __name__ == "__main__":
    main()
