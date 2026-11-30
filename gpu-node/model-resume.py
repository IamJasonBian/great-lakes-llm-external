"""Start the model server again after it went down from heat, once the GPU has cooled.

Run every minute by a30-model-resume.timer. It only ever starts a30-model.service; it never stops it.
The model is brought back when all of these hold:
  - the service is down because it crashed, because the machine rebooted while it was running (a card
    that reaches its shutdown temperature drops off the bus and needs a reboot), or because a guard left
    a marker in ~/llm/heat-trip. A plain `systemctl --user stop` is treated as deliberate and left alone.
  - ~/llm/model.hold does not exist (touch it to keep the model off whatever happens).
  - the GPU answers and has read RESUME_C (80 C) or cooler on COOL_CHECKS (2) runs in a row. 80 is 10 C under
    the card's max operating temperature and above the 76-80 C it idles at with today's cooling.
A crash or reboot is not proof of heat; the temperature check is what makes resuming safe either way.

TODO internal guards (not built; this script is the resume half only):
  - gate: at 85 C refuse new requests but let the running one finish; reopen at 80 C. Needs the Studio
    dispatcher to ask this box for its temperature before routing an A30 request.
  - stop: at 90 C for 60 s, 92 C, or a thermal-slowdown flag, stop a30-model.service and write
    ~/llm/heat-trip so this script resumes it.
  - fault: when nvidia-smi stops answering, stop retrying and alert; today this script only logs it.
  - backoff: double the cool-down when it trips again within 10 minutes; stay off after 3 trips an hour.
  - power cap: `sudo nvidia-smi -pl 100` at boot to slow heating (needs root).
"""
import json
import os
import subprocess
import time
from pathlib import Path

UNIT = "a30-model.service"
LLM = Path.home() / "llm"
STATE, HOLD, MARKER, LOG = LLM / "model-resume.json", LLM / "model.hold", LLM / "heat-trip", LLM / "logs/model-resume.log"
RESUME_C = float(os.environ.get("A30_RESUME_C", 80))
COOL_CHECKS = int(os.environ.get("A30_RESUME_COOL_CHECKS", 2))


def decide(state: dict, obs: dict) -> tuple[dict, bool, str]:
    """Work out what to do from the saved state and what was just observed.

    Args:
        state: Saved between runs: was_active, boot_id, tripped, reason, cool_checks.
        obs: active (unit running or restarting itself), result (systemd Result), boot_id, hold, marker,
            temp (None when nvidia-smi fails).

    Returns:
        (new state, whether to start the unit, one-line status).
    """
    s = {"was_active": False, "tripped": False, "reason": "", "cool_checks": 0, **state, "boot_id": obs["boot_id"]}
    if obs["active"]:
        return {**s, "was_active": True, "tripped": False, "reason": "", "cool_checks": 0}, False, "model running"
    if not s["tripped"]:
        if obs["result"] != "success":
            s.update(tripped=True, reason=f"the service failed ({obs['result']})")
        elif s["was_active"] and state.get("boot_id") not in (None, obs["boot_id"]):
            s.update(tripped=True, reason="the machine rebooted while the model was running")
        elif obs["marker"]:
            s.update(tripped=True, reason="a guard marked a heat trip")
        else:
            return {**s, "was_active": False}, False, "model stopped on purpose; leaving it off"
    s["was_active"] = False
    why = f"model down: {s['reason']}"
    if obs["hold"]:
        return {**s, "cool_checks": 0}, False, f"{why}; {HOLD} exists, not resuming"
    if obs["temp"] is None:
        return {**s, "cool_checks": 0}, False, f"{why}; GPU not answering, cannot resume (reboot or driver reload needed)"
    if obs["temp"] > RESUME_C:
        return {**s, "cool_checks": 0}, False, f"{why}; waiting to cool to {RESUME_C:g} C or below"
    s["cool_checks"] += 1
    if s["cool_checks"] < COOL_CHECKS:
        return s, False, f"{why}; cool ({s['cool_checks']} of {COOL_CHECKS} checks)"
    return {**s, "tripped": False, "reason": "", "cool_checks": 0}, True, f"{why}; GPU at {obs['temp']:g} C, starting the model"


def run(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()


def observe() -> dict:
    show = dict(l.split("=", 1) for l in run("systemctl", "--user", "show", UNIT, "-p", "ActiveState,Result").splitlines())
    try:
        temp = float(run("nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits").splitlines()[0])
    except (IndexError, ValueError, OSError, subprocess.TimeoutExpired):
        temp = None
    return {
        # "activating" covers systemd's own restart loop after a crash: it is already retrying.
        "active": show.get("ActiveState") in ("active", "activating", "reloading"),
        "result": show.get("Result", "success"),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "hold": HOLD.exists(), "marker": MARKER.exists(), "temp": temp,
    }


def main() -> None:
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        state = {}
    new, start, msg = decide(state, observe())
    if start:
        run("systemctl", "--user", "reset-failed", UNIT)
        run("systemctl", "--user", "start", UNIT)
        MARKER.unlink(missing_ok=True)
    if msg != state.get("last_msg"):  # log changes, not every minute
        with LOG.open("a") as f:
            f.write(f"{time.strftime('%F %T')} {msg}\n")
    STATE.write_text(json.dumps({**new, "last_msg": msg}))


if __name__ == "__main__":
    main()
