# GPU node (A30): runbook and record

Hardware drawing for the build: <https://iamjasonbian.github.io/chasethedice/papers/a30-homelab/component-specs/drawing/>

## Status (2026-11-29 20:16)

**Inkling is OFFLINE.** The card overheated. `a30-model.service` is stopped and disabled. Do not re-enable until cooling is fixed.

```bash
# re-enable only after cooling is fixed
systemctl --user enable --now a30-model.service
```

- The dispatch route and the Open WebUI card remain in place.
- While the box is down, `inkling-2-mini` drops out of the Studio's model list.

## The box

| Item | Value |
|---|---|
| Tailscale name / IP | `gpu-node` / `<gpu-node-ip>` |
| Laptop SSH alias | `a30` (used by `console/run.sh`, `netbench.py`) |
| User | your login |
| GPU | NVIDIA A30 24 GB (passive, 165 W), driver 595.99.02 |
| OS | Ubuntu 26.04.1 |
| CPU / RAM / disk | Intel Core Ultra 9 285K (24 CPUs) / 29 GiB / 1.9 TB NVMe |
| Board | Gigabyte Z890 EAGLE WIFI7 PLUS |

No git, cmake or docker on the box. Everything lives under `~/llm`, installed without sudo.

## Model and serving

| Item | Value |
|---|---|
| Model | Thinking Machines Inkling 2 Mini (26.4B params, Apache 2.0) |
| Weights | Unsloth `Mainline_Support/Inkling-2-Mini-UD-Q4_K_M` GGUF, 16.61 GB |
| Why `Mainline_Support` | The root-level files in that repo use a layout only Unsloth's builds read; mainline needs llama.cpp b12611 or later |
| Runtime | llama.cpp prebuilt b12853, CUDA 12.8 build plus its cudart bundle (`gpu-node/fetch.sh`) |
| Flags | alias `inkling-2-mini`, `-ngl 99`, `-c 32768`, `--parallel 1`, `--jinja` |
| Bind | tailnet address, port 8090; API key from `~/llm/a30.key` |
| Vision | No projector loaded (text only) |
| Measured | 44 tok/s single stream, 17.2 GB VRAM at 32K context, about 30 s from start to healthy |
| Service | systemd `--user` unit (`gpu-node/a30-model.service`), linger enabled |

Files: `gpu-node/serve-model.sh` and `gpu-node/a30-model.service` run from `~/llm` on the box.

## Networking

```
Open WebUI :3000
   -> dispatch 127.0.0.1:8080 (Studio)
        -> Ornith           127.0.0.1:8090   (MLX, 2 slots)
        -> claude-code*     127.0.0.1:8091   (no queue)
        -> inkling-2-mini   <gpu-node-ip>:8090 (A30, 1 slot, own queue)
```

- Studio to A30 is a direct tailnet link over the LAN (3 ms).
- llama-server listens only on the tailnet address; requests without the key get 401.
- Dispatch replaces the client's `Authorization` header with the key (`A30_API_KEY`).
- If the A30 is off, Inkling requests fail within 5 s with a 502 and the model leaves `/v1/models`. Other models are unaffected.
- `ufw` is active on the box and the Studio still connects (rules not inspected, no sudo).
- `A30_SLOTS` must equal `--parallel`.
- Dispatch config is read from `~/.config/great-lakes/a30.env` (`A30_UPSTREAM`, `A30_MODELS`, `A30_SLOTS`, `A30_API_KEY`).

## Logs and checks

```bash
# model server log
ssh a30 'tail -F ~/llm/logs/llama-server.log'

# GPU memory, temperature, power, utilisation
ssh a30 'nvidia-smi --query-gpu=memory.used,temperature.gpu,power.draw,utilization.gpu --format=csv -l 2'

# dispatch lines for the A30
ssh studio 'tail -F ~/llm/logs/dispatch.log | grep --line-buffered gpu=a30'

# dispatch status (A30 queue under backends.a30)
ssh studio 'curl -s http://127.0.0.1:8080/dispatch/status' | python3 -m json.tool

# service state
ssh a30 'systemctl --user status a30-model.service; journalctl --user -u a30-model.service -n 30'
```

Heartbeat log: `~/llm/logs/heartbeat.log` on the box.

## Deploy record

| Item | Record |
|---|---|
| Studio | `dispatch.py` and `serve-dispatch.sh` replaced 2026-11-29 19:41; backups `*.bak-a30-20261129-1945` |
| Restart | Zero live connections on :8080/:8091; killed the `serve-dispatch.sh` zsh, then the python child. launchd respawns in about 1 s; no sudo needed |
| Verified via :8080 | `inkling-2-mini`, Ornith, `claude-code/haiku` |
| Open WebUI | One `model` row `inkling-2-mini`, named "🍦 Inkling Ice Cream", cloned from the Ornith row's meta with vision false; backup `webui.db.bak-inkling-20261129-1945`; never confirmed in the browser |
| Rollback | Restore the two dispatch backups and restart dispatch; delete the model row |

## Thermal incident and fix order

Short answer: an airflow problem; no software setting fixes it.

Idle-to-incident readings (Inkling 2 Mini Q4, 17.2 GB on the card):

| Time | State | Temp | Power |
|---|---|---|---|
| 19:33 | idle, nothing loaded, box up 4.5 h | 61 °C | 35 W |
| 19:45 | after four short generations | 65 °C | 39 W |
| 19:53 | idle, model loaded | 73 °C | 44 W |
| 19:58 | one generation running | 76 °C | 81 W |
| 20:07 | idle, model loaded | **90 °C** | 55 W |
| 20:08 | model server stopped, VRAM empty | 90 °C | 56 W |
| 20:16 | nothing loaded | 88 °C | 53 W |

At 20:07 throttle reason was `0x20` (SW Thermal Slowdown); 677 s of slowdown in total. It never needed load, and it did not cool down after unload.

Card limits (from the driver):

| Limit | Value |
|---|---|
| Max operating temperature | 90 °C |
| Slowdown / shutdown | 97 °C / 100 °C |
| Power limit default / max | 165 W |
| Power limit minimum | **100 W** |

Thermal resistance, assuming a 25 °C room (not measured): 36 °C rise at 35 W (1.0 °C/W) and 64 °C at 53 W (1.2 °C/W), about 1.1 °C/W.

- Sustainable power today: (90 - 25) / 1.1 = about 59 W. A loaded idle model sits at 55 W.
- Full power needs about 0.36 °C/W: (85 - 25) / 165. Cooling must be roughly 3x better.

**Why a power cap cannot help:** the floor is 100 W, but the card already overheats at 53 W idle draw, and 100 W through 1.1 °C/W is far past shutdown. A cap only becomes useful after airflow is fixed.

Fix order:

1. Ducted shroud and fan through the heatsink fins (about 90 mm extra behind the 267 mm card). Case fans alongside the card are not enough.
2. Run that fan flat out, or drive it from GPU temperature. Linux exposes no PWM control on this board, so a fixed full-speed fan is the simple answer.
3. Add a watchdog before turning the model back on: read `nvidia-smi` every 15 s, stop the server at 85 °C, allow restart below 70 °C.
4. Then measure: 10 minutes of steady decode at 165 W, 130 W, 100 W; keep the highest cap under 85 °C.
5. Smaller savings: unload the model when idle; run the box headless.

Checks to rerun after the fix:

| Check | Pass |
|---|---|
| Idle, model loaded, 30 minutes | under 60 °C and flat |
| Steady decode, 10 minutes | under 85 °C, throttle reasons `0x0` or `0x1` |
| SW Thermal Slowdown counter | does not increase during the run |
| Thermal resistance at full load | at or below 0.36 °C/W |
| Fan unplugged, model serving | watchdog stops the server by 85 °C |

## Capacity reporting (heartbeat)

**Design: push, not poll or SSE.** `gpu-node/heartbeat.py` posts a capacity sample every 15 s to a metrics
collector (`POST $HARNESS_URL/v1/metrics/samples`). Pushing keeps the inference key on the box and needs only
outbound calls.

1. Give the collector a key for this node.
2. On the node, write `~/llm/heartbeat.env` (mode 600) from `config/heartbeat.env.example`:
   `HARNESS_URL`, `HARNESS_KEY`, `HEARTBEAT_HOST`.
3. `systemctl --user enable --now a30-heartbeat.service`

Known gap: `queued_jobs` is sent as 0 because the waiting count lives in the studio dispatcher.

## Model choice

Inkling 2 Mini is the pick for a 24 GB card: it matches or beats the runner-up on most coding and agent benchmarks while fitting at Q4 with 32K context. Runner-up: Qwen3.8-27B Q4_K_M (16.8-19.0 GB), then Devstral Small 2. Estimate miss: 100+ tok/s was guessed; 44 tok/s measured.

| Benchmark (vendor-reported, Inkling model card) | Inkling 2 Mini | Qwen3.8-27B |
|---|---|---|
| SWE-bench Verified | 79.2 | 77.8 |
| SWE-bench Pro v2 Hard | 77.9 | 73.8 |
| DeepSWE v1.1 | 48.2 | 42.2 |
| Terminal Bench v2.1 | 71.6 | 73.0 |
| MCP Atlas | 82.7 | 77.3 |
| AA Index v5.0 | 20.1 | 20.1 |

## Open items

- Request and workload shapes with measured limits, and the task list: [gpu-node/TODO.md](../gpu-node/TODO.md). Client benchmark: `python3 gpu-node/netbench.py -n 100` (slot phase runs at one connection and only when the GPU is at or below 78 °C).

- Cooling (ducted fan).
- Temperature watchdog: stop at 85 °C, allow restart below 70 °C (not built).
- Persistence mode: `sudo nvidia-smi -pm 1`.
- Vision projector.
- Studio `status.py` / `health_log.py` rows for the A30.
- Open WebUI findings (read-only audit):
  - web search points at 127.0.0.1:8094, where nothing listens
  - arena off, 0 feedback rows
  - no token/latency logging
  - version 0.13.0 (0.13.5 is current)
  - the Studio URL may be a public Funnel (unconfirmed)
- Suggested baseline order: fix web search; endpoint speed test (llama-benchy or GuideLLM); turn on arena; tool-calling eval; token/latency logging in dispatch.

## Daily archive

`a30-archive-logs.timer` runs `archive-logs.sh` at 00:05 for the day that just ended and writes
`~/llm/archive/<day>/gpu-history.csv.gz` (that day's samples; the live history keeps only 24 h) and
`llama-server.log.gz` (what the server logged since the previous run). Its own log is
`~/llm/logs/archive.log`. Run a day by hand with `~/llm/archive-logs.sh 2026-11-29`; re-running is safe.
Install: copy the script to `~/llm/`, the two units to `~/.config/systemd/user/`, then
`systemctl --user enable --now a30-archive-logs.timer`.

## Resume after a heat trip

`a30-model-resume.timer` runs `model-resume.py` every minute. It only ever starts `a30-model.service`:
when the service crashed, when the machine rebooted while the model was running, or when a guard left
`~/llm/heat-trip`, and only once the GPU has read 80 C or cooler on two checks in a row. A plain
`systemctl --user stop a30-model.service` is treated as deliberate and left alone; `touch ~/llm/model.hold`
keeps the model off whatever happens. State changes are logged to `~/llm/logs/model-resume.log`.
Thresholds: `A30_RESUME_C`, `A30_RESUME_COOL_CHECKS`. Tests: `python3 gpu-node/test_model_resume.py`.
Install: copy the script to `~/llm/`, the two units to `~/.config/systemd/user/`, then
`systemctl --user enable --now a30-model-resume.timer`.

Not built yet (TODOs at the top of `model-resume.py`): the guards that would stop the model before the card
protects itself: a request gate at 85 C, a stop at 90 to 92 C, a fault state when the GPU drops off the bus,
back-off on repeated trips, and a power cap at boot. Until then the only protection is the card's own
(clocks slowed at 90 C and 97 C, shutdown at 100 C).
