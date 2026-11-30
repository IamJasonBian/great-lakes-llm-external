# A30 Console

One localhost page for the A30 box (`gpu-node`, ssh alias `a30`):

- **GPU**: live `nvidia-smi` readings every 2.5 s: clock vs max, throttle reasons, temperature against the 90/97/100 °C limits, VRAM, power, compute processes, and history charts (temp, clock, power, util over 15m / 1h / 6h / 24h, throttled periods marked) drawn by `history.js` from `/api/metrics/history`.
- **Terminal**: an interactive shell on the box through Open Terminal (`nvitop`, `htop` and the rest work).
- **Model**: read-only view of `a30-model.service` (llama-server): health, alias, file and size, context, slots, build, unit state, serve flags, log tail.

## Hosted on the box

`a30-console.service` (systemd `--user`, in `gpu-node/systemd/`) runs the same `server.py` on the box, bound to the
tailnet address, so the page works without the laptop: `http://<gpu-node>:9310/`. Host-specific values
(bind address, host names, extra origins) go in `~/llm/console.env` (see `config/console.env.example`). It reads the Open Terminal key from `~/llm/open-terminal.env` locally and
talks to Open Terminal on `127.0.0.1:8000` with no tunnel. Every device on the tailnet can open the
page, including the terminal. Log: `~/llm/logs/console.log`. Stop it with
`systemctl --user disable --now a30-console.service`.

## Run on the laptop

```sh
./run.sh                  # foreground
nohup ./run.sh > server.log 2>&1 &   # background
```

Open http://127.0.0.1:9310/. `run.sh` recreates the ssh tunnel `127.0.0.1:18000 -> box 127.0.0.1:8000` if it is down, then starts `server.py` with `uv`.

## How it works

`server.py` (aiohttp) serves `index.html` and three routes:

- `GET /api/gpu`, `GET /api/model`: each runs one batched shell command on the box through Open Terminal `POST /execute` and returns parsed JSON. Results are cached for 2 s so several tabs share one call.
- `WS /api/term`: creates a PTY with `POST /api/terminals`, attaches to `ws://.../api/terminals/{id}` with first-message auth, relays binary keystrokes and output plus `resize` frames, and deletes the PTY when the tab closes.

## Secrets

- The Open Terminal key lives on the box in `~/llm/open-terminal.env`. The server reads it over ssh at start and keeps it in memory only. It is never written on the laptop, logged, or sent to the browser; command output is scrubbed of it before it leaves the server.
- The model key `~/llm/a30.key` never leaves the box: model queries run box-side with `curl`.

## Exposure

The server binds `127.0.0.1:9310` only and the tunnel binds `127.0.0.1:18000` only. Nothing is reachable from other machines. The app changes nothing on the box: GPU and model views are read-only commands, and the only thing it creates is the terminal session you open.

## Hosted copy

`index.html` also works as a static page hosted anywhere. Point it at a console server with
`?api=http://127.0.0.1:9310` or `<meta name="console-api" content="http://127.0.0.1:9310">`, and add the
page's origin to `A30_CONSOLE_ORIGINS` on that server. The server answers browsers only from its own origin
and from `A30_CONSOLE_ORIGINS`, checks the Host header, and refuses every other origin, including on the
terminal socket.

## Metrics for agents

`curl http://gpu-node:9310/robots.txt` (also `/llms.txt` and `/api`) lists the read-only endpoints:
`/api/clock`, `/api/temp`, `/api/metrics` and `/api/metrics/history?minutes=&step=&fields=&format=`.
The server samples `nvidia-smi` every 5 s on the box (every 30 s through Open Terminal elsewhere),
keeps 24 h in memory and appends to `A30_CONSOLE_HISTORY` (`~/llm/logs/gpu-history.csv` on the box)
so history survives a restart. No key; the Host and Origin guard still applies.
