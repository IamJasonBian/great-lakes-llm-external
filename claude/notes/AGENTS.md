# great-lakes-llm

A self-hosted LLM stack for a home lab: an Apple-silicon **studio** host serving a local MLX model, Claude Code
and web tools behind one OpenAI-compatible endpoint, plus an optional NVIDIA **GPU node** (A30) that the
studio dispatches to over Tailscale. It also has a web console and an iOS app for watching the GPU and model
and opening a terminal on the node.

- **Infrastructure overview** (hosts, tailnet endpoints, benchmarks): <https://iamjasonbian.github.io/chasethedice/infra/>
- **GPU node hardware drawing** (A30 inference host fit-check, power budget, parts list): <https://iamjasonbian.github.io/chasethedice/papers/a30-homelab/component-specs/drawing/>

## Architecture

```
            Open WebUI :3000  ◄── Tailscale Funnel (optional public link)
                   │
                   ▼
  studio ── dispatch :8080  (fair queue per client, OpenAI-compatible /v1)
                   ├─► local MLX model       127.0.0.1:8090   studio/model
                   ├─► Claude Code wrapper   127.0.0.1:8091   studio/claude
                   └─► GPU node llama-server <tailnet>:8090   gpu-node   (own slots and queue)

  tools for Open WebUI:  claude_tool :8092 · browse_tool :8093 · chrome_search :8094 · browser-mcp
  status page :9300 · health log

  gpu-node ── llama-server :8090 · console :9310 (tailnet) / :9319 (Funnel) · heartbeat · heat-trip resume
                   ▲
                   └── console/index.html (browser) · ios/ (SwiftUI app)
```

## Layout

| Path | What |
|---|---|
| `studio/dispatch/` | `dispatch.py`: fair dispatcher in front of every model; routes `A30_MODELS` to the GPU node |
| `studio/model/` | MLX server with memory caps and a watchdog supervisor; Open WebUI launcher |
| `studio/claude/` | Claude Code CLI as an OpenAI-compatible model (`claude_wrapper.py`) and as an OpenAPI tool |
| `studio/tools/` | Web search and page reading for Open WebUI (Safari and headless Chromium) |
| `studio/status/` | Machine-load and service-health page, health logger, one-shot stack snapshot |
| `studio/ops/` | Install the services as boot-time LaunchDaemons; switch to boot-time `tailscaled` |
| `gpu-node/` | llama-server launcher, model fetch, heartbeat, heat-trip auto-resume, log archive, network benchmark, systemd units, `install.sh` |
| `console/` | GPU node console: aiohttp server plus a single-page UI (live GPU readings, history charts, model panel, xterm terminal) |
| `ios/` | SwiftUI client for the console (`A30Kit` package + app sources) |
| `ios-dist/` | Over-the-air iOS installs over Tailscale: `taildrop.sh` build/publish script, Go install store (`taildrop/server`), Go ASC device registrar (`taildrop/ascreg`) |
| `browser-mcp/` | MCP server driving a persistent browser profile, with search-only / cart guards |
| `config/` | Example env files. Every host-specific value (addresses, keys, names) lives in these, not in code |
| `docs/` | Runbooks: `studio-ops.md`, `gpu-node.md` |
| `tests/` | End-to-end tests of the dispatcher and Claude wrapper against fake upstreams |

## Quick start

### Studio (macOS, Apple silicon)

```sh
git clone <this repo> ~/great-lakes-llm && cd ~/great-lakes-llm
mkdir -p ~/.config/great-lakes && cp config/studio.env.example ~/.config/great-lakes/studio.env   # edit as needed
studio/model/serve-model.sh &          # MLX model on :8090
studio/dispatch/serve-dispatch.sh &    # dispatcher on :8080
studio/model/serve-webui.sh            # Open WebUI on :3000
```

To run everything at boot instead: `sudo /usr/bin/python3 studio/ops/boot-services-install.py`
(see [docs/studio-ops.md](../../docs/studio-ops.md)).

### GPU node (Linux, NVIDIA)

```sh
gpu-node/install.sh                    # scripts + console into ~/llm, units into systemd --user
~/llm/fetch.sh                         # llama.cpp CUDA build + model weights
cp config/a30-node.env.example ~/llm/a30-node.env      # edit
cp config/console.env.example  ~/llm/console.env       # edit
systemctl --user enable --now a30-model a30-console
```

Then set `A30_UPSTREAM`, `A30_MODELS`, `A30_SLOTS` and `A30_API_KEY` in the studio env file. See
[docs/gpu-node.md](../../docs/gpu-node.md) for the runbook, the thermal notes and the workload limits.

### Console and iOS app

- Console on the node: `http://<gpu-node>:9310/`. From a laptop: `A30_CONSOLE_SSH=<ssh-alias> console/run.sh`,
  then open `http://127.0.0.1:9310/`. See [console/README.md](../../console/README.md).
- iOS: see [ios/README.md](../../ios/README.md). Server presets come from Info.plist.

## Configuration

Code has no addresses built in. Defaults are loopback; everything else comes from environment variables:

| Variable | Used by | Meaning |
|---|---|---|
| `LLM_ENV`, `LLM_LOGS` | studio scripts | env file path (default `~/.config/great-lakes/studio.env`), log dir (default `~/llm/logs`) |
| `A30_UPSTREAM`, `A30_MODELS`, `A30_SLOTS`, `A30_API_KEY` | dispatcher | GPU node route |
| `PUBLIC_URL` | status page | adds a reachability row for your public link |
| `A30_HOST` | node llama-server | bind address (the node's tailnet IP) |
| `A30_CONSOLE_HOST`, `A30_CONSOLE_HOSTS`, `A30_CONSOLE_ORIGINS` | console | bind address, accepted Host names, allowed browser origins |
| `A30_CONSOLE_SSH`, `A30_MODEL_URL`, `A30_MODEL_FILE` | console, netbench | node ssh alias, llama-server URL, GGUF path |
| `HARNESS_URL`, `HARNESS_KEY` | heartbeat | metrics collector to push capacity samples to |

Secrets (API keys, Claude token, console password) live in files with mode 600 outside the repo.

## Tests

```sh
python3 -m unittest discover -s tests       # dispatcher + Claude wrapper, no GPU or model needed
python3 gpu-node/test_model_resume.py       # heat-trip resume rules
(cd ios/A30Kit && swift test)               # iOS models, status rules, history maths
(cd ios-dist/taildrop/server && go test ./...)   # OTA install store
```
