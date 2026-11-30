# A30 server TODO: workload shapes

Box: `gpu-node` (ssh `a30`). Ultra 9 285K (24 cores), 29 GB RAM, one passive NVIDIA A30 (24 GB).
Serves `inkling-2-mini` through llama-server on `:8090`, one slot. Console: https://<gpu-node>.<tailnet>.ts.net/.

Measured 2026-11-29, one run per row. Sources: `gpu-node/netbench.py` from the laptop (zero-token and no-slot rows),
hand-sent requests on the box (generation rows), `~/llm/logs/llama-server.log` (tok/s, per-request time),
`~/llm/logs/gpu-history.csv` at 5 s sampling (temperature, power). Reviewed against the log and history on 2026-11-30.

Read every temperature peak as a lower bound: 5 s sampling gives one or two samples per test, and 90 °C is where slowdown starts.

## Limits

| Limit | Value |
|---|---|
| GPU idle, model loaded | 76 to 79 °C settled; 79 to 83 °C in the minutes after load; 46 W; 17 GB VRAM used |
| GPU, no model, cold start | 61 °C, 35 W (one hand-entered reading; not a baseline) |
| GPU, no model, warm | 77 °C, 44 W, 28 minutes after the model was stopped (hand-entered) |
| GPU max operating / slowdown / shutdown | 90 / 97 / 100 °C (die sensor only) |
| GPU power limit | 165 W, minimum 100 W |
| Free VRAM with model loaded | about 7 GB |
| CPU idle | 24 °C |
| HTTP request on a new connection, laptop to box | about 115 ms, roughly two round trips at 50 ms ping |

## Request shapes (llama-server)

Requests/s here is what one laptop client saw over the tailnet with a new connection per request. It equals
connections ÷ latency, so it is a client limit, not server capacity. One slot at 22 ms per request allows about 45 slot requests/s.

| Shape | Example | GPU work per request | Client-observed | Heat | Logged |
|---|---|---|---|---|---|
| No-slot | `GET /health` (others not measured: `/props`, `/slots`, `/v1/models`, `/tokenize`) | none | 119 req/s at 16 connections, 0 errors | none (79 °C flat) | no |
| Zero-token slot, 1 connection | `POST /completion {"prompt":"ping","n_predict":0,"cache_prompt":true}` | 1 token decode, 31 ms (GPU clock idles at 930 MHz) | 6.2 req/s, p50 147 ms | no measurable change (79 to 80 °C) | yes |
| Zero-token slot, 4 connections | same | 1 token decode, 22 ms; about 53% GPU duty | 24 req/s | 90 °C, 128 W after 6.6 s; 164 of 200 sent | yes |
| Short generation | 32 tokens, 0.85 s | 32 decodes | 43 tok/s | 82 °C, 148 W on one on-box read; too short for the history to resolve | yes |
| Medium generation | 200 tokens, 5.2 s | 200 decodes | 45.6 tok/s | 86 °C, 153 W (one sample) | yes |
| Two back to back | 200 + 276 tokens, 1.1 s apart | 476 decodes | about 45 tok/s | 90 °C, 155 W, SW Thermal Slowdown; 79 °C a minute later | yes |
| Sustained | 575 to 1550 tokens, late in a hot session | | 9.6 tok/s (down from 44.7, then 40.4, then 23.6) | 90 °C; thermal cause likely, not proven | yes |

A zero-token request is not free: it costs the same GPU pass as one generated token.

Throttling seen since the restart: 21:03 (500-token task, still 44.8 tok/s) and 23:40 (the back-to-back pair).
The driver's SW Thermal Slowdown counter reads 677 s in total.

## Workload shapes (not set up)

| Shape | Needs | Status |
|---|---|---|
| CPU batch (Spark `local[24]`, NumPy, CPU PyTorch/JAX) | Java and Spark, `uv` (none installed) | untested; 29 GB RAM is the cap |
| GPU Python (PyTorch, `jax[cuda12]`) | venv only; wheels ship the CUDA runtime | untested; 7 GB VRAM unless the model is stopped |
| CUDA kernels | `nvcc` (not installed), or CuPy `RawKernel` / Numba | untested |
| Spark on GPU (RAPIDS) | cuDF, RAPIDS Accelerator | untested; lowest priority |

## TODO

Cooling (blocks every GPU shape)

- [ ] Add ducted airflow or a dedicated fan through the A30.
- [ ] Target: at most 80 °C at steady state under 10 minutes of continuous generation, at recorded ambient. Idle temperature is a secondary reading.
- [ ] Re-test with the protocol below before and after the change.

Thermal test protocol (replaces the one-shot reads above)

- [ ] Log on the box at 500 ms: `nvidia-smi --query-gpu=timestamp,temperature.gpu,power.draw,utilization.gpu,clocks_throttle_reasons.active --format=csv -lms 500`.
- [ ] Gate each run on the same start: model loaded, no requests, temperature within 1 °C for 5 minutes. Record intake air temperature and fan settings.
- [ ] Load: one fixed prompt and `n_predict`, sent from the box, for 30 s or until an on-box guard at 86 °C fires.
- [ ] Keep logging 15 minutes after. Report start, peak, slope after the first 5 s, mean power, tok/s, throttle flags, time back to within 1 °C of start.
- [ ] Three repeats per condition; change one variable at a time.

Serving

- [ ] Power-cap sweep with the protocol: `sudo nvidia-smi -pl` at 165, 140, 120, 100 W.
- [ ] Duty cycle, after the cooling change: 200-token burst plus rest R, cycled until the peak is stable within 1 °C over 10 cycles; report the converged peak per R.
- [ ] Add a rate limit in front of `:8090` sized from the duty cycle (one slot; concurrent requests only queue).
- [ ] Turn on request logging (`-lv 4` in `~/llm/serve-model.sh`, untested) so no-slot requests show in the console tail; needs a service restart.
- [ ] Find what else sends requests to `:8090`: a 276-token task at 23:40 and 32- and 128-token tasks at 23:55 to 23:57 were not part of these tests.

Benchmark (`gpu-node/netbench.py`)

- [ ] Report server time from `timings.prompt_ms` in each `/completion` response instead of discarding it.
- [ ] Run the no-slot phase on the box against the server directly for a real ceiling; make it duration-based with three repeats.
- [ ] Guard: sample temperature on the box at 1 Hz. Reading through the console, the 84 °C guard reacted in 5 to 8 s and let the card reach 90 °C.
- [ ] Measure `/props`, `/slots`, `/v1/models`, `/tokenize` separately.

Exposure

- [ ] The console is on Tailscale Funnel (public). Decide whether `/api/model` (serve flags, paths, log tail) should need the sign-in the terminal already has.

Other workloads (after cooling)

- [ ] CPU: run a Spark `local[24]` job and watch `/api/temp` for case-heat effect on the GPU.
- [ ] GPU: PyTorch venv smoke test with the model stopped (`systemctl --user stop a30-model.service`).
- [ ] Decide between Docker with the NVIDIA container toolkit and plain venvs for isolating workloads.
