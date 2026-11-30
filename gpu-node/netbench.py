#!/usr/bin/env python3
"""Benchmark llama-server request handling on the A30 box from a client on the tailnet.

Each slot task is POST /completion with n_predict=0 and a cached one-token prompt:
the server selects the slot, launches the task and releases it (the same log lines
as a real run). It costs one token decode on the GPU, about 22 to 31 ms, so slot
phases heat the card as their rate rises. The no-slot phase hits /health only.

Requests/s is what this client sees with a new connection per request, not server capacity.

Usage: netbench.py [-n REQUESTS] [-c CONCURRENCY ...] [--slot-c CONCURRENCY ...] [--start TEMP_C] [--stop TEMP_C]
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SSH = os.environ.get("A30_SSH", "a30")                                  # ssh alias of the GPU node
SERVER = os.environ.get("A30_MODEL_URL", "http://127.0.0.1:8090")       # its llama-server
CONSOLE = os.environ.get("A30_CONSOLE_URL", "http://127.0.0.1:9310")    # its console (public link to test Funnel)
BODY = json.dumps({"prompt": "ping", "n_predict": 0, "cache_prompt": True}).encode()


def gpu() -> dict:
    """Return the console's latest GPU snapshot (temp, power, util)."""
    with urllib.request.urlopen(f"{CONSOLE}/api/metrics", timeout=10) as r:
        return json.load(r)


def call(path: str, key: str, body: bytes | None) -> float:
    """Make one request and return its latency in milliseconds.

    Raises:
        urllib.error.URLError: If the server refuses or times out.
    """
    req = urllib.request.Request(SERVER + path, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()
    return (time.perf_counter() - start) * 1000


def phase(name: str, path: str, key: str, body: bytes | None, n: int, conc: int, stop_c: float) -> bool:
    """Run n requests at the given concurrency and print one result row.

    Returns:
        False when the thermal guard tripped and the run should end.
    """
    lat, errors, halt = [], [], threading.Event()

    def one(_):
        if halt.is_set():
            return
        try:
            lat.append(call(path, key, body))
        except Exception as e:  # count it; the row reports how many failed
            errors.append(str(e))

    def guard():
        while not halt.wait(2):
            try:
                hot = gpu()["temp"] >= stop_c
            except Exception as e:  # no reading means no guard: stop
                errors.append(f"guard: {e}")
                hot = True
            if hot:
                halt.set()

    watcher = threading.Thread(target=guard, daemon=True)
    watcher.start()
    start = time.perf_counter()
    with ThreadPoolExecutor(conc) as pool:
        list(pool.map(one, range(n)))
    wall = time.perf_counter() - start
    tripped = halt.is_set()
    halt.set()
    if not lat:
        print(f"{name:<10} c={conc:<3} no successful requests ({errors[:1]})")
        return False
    lat.sort()
    q = lambda p: lat[min(len(lat) - 1, int(len(lat) * p))]
    g = gpu()
    print(f"{name:<10} c={conc:<3} ok={len(lat):<5} err={len(errors):<3} {len(lat) / wall:7.1f} req/s  "
          f"p50={statistics.median(lat):6.1f}ms p95={q(.95):6.1f}ms max={lat[-1]:6.1f}ms  "
          f"gpu={g['temp']:.0f}C {g['power']:.0f}W")
    if tripped:
        print(f"STOP: GPU reached {stop_c:.0f}C, or its temperature could not be read")
    return not tripped


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-n", type=int, default=200, help="requests per phase")
    ap.add_argument("-c", type=int, nargs="+", default=[1, 4, 16], help="no-slot concurrency levels")
    ap.add_argument("--slot-c", type=int, nargs="+", default=[1], help="slot concurrency levels (each request is a GPU pass)")
    ap.add_argument("--start", type=float, default=78, help="skip slot phases unless the GPU is at or below this temperature")
    ap.add_argument("--stop", type=float, default=84, help="stop when the GPU reaches this temperature")
    args = ap.parse_args()

    key = subprocess.run(["ssh", SSH, "cat ~/llm/a30.key"], capture_output=True, text=True, check=True).stdout.strip()
    g = gpu()
    print(f"start gpu={g['temp']:.0f}C {g['power']:.0f}W  ({args.n} requests per row)")
    for conc in args.c:
        if not phase("no-slot", "/health", key, None, args.n, conc, args.stop):
            sys.exit(1)
    for conc in args.slot_c:
        temp = gpu()["temp"]
        if temp > args.start:
            sys.exit(f"slot phase skipped: GPU at {temp:.0f}C, above the {args.start:.0f}C start limit")
        if not phase("slot", "/completion", key, BODY, args.n, conc, args.stop):
            sys.exit(1)
    time.sleep(6)  # the console samples every few seconds
    g = gpu()
    print(f"end   gpu={g['temp']:.0f}C {g['power']:.0f}W")


if __name__ == "__main__":
    main()
