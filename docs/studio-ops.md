# Studio host ops (macOS)

Everything runs as boot-time LaunchDaemons, so it survives reboots, power loss, logouts and console user switches (FileVault is off, so the Studio boots straight to the login window).

| Label | What | Port |
|---|---|---|
| `com.tailscale.tailscaled` | open-source tailscaled (tailnet + Funnel) | – |
| `com.greatlakes.model` | `studio/model/serve-model.sh` → MLX server | 8090 |
| `com.greatlakes.dispatch` | `studio/dispatch/dispatch.py` | 8080 |
| `com.greatlakes.claude` | `studio/claude/claude_wrapper.py` | 8091 |
| `com.greatlakes.claude-tool` | `studio/claude/claude_tool.py` | 8092 |
| `com.greatlakes.browse-tool` | `studio/tools/browse_tool.py` | 8093 |
| `com.greatlakes.webui` | Open WebUI (`studio/model/serve-webui.sh`) | 3000 |
| `com.greatlakes.status` | `studio/status/status.py` | 9300 |
| `com.greatlakes.health-log` | `studio/status/health_log.py` → `$LLM_LOGS/health.log` | – |

Public URL: https://<studio>.<tailnet>.ts.net/ → Funnel → `127.0.0.1:3000`.

## Services

```sh
# health
curl -s 127.0.0.1:9300/api/status | python3 -m json.tool
tail -f ~/llm/logs/health.log
for n in model dispatch claude claude-tool browse-tool webui status health-log; do
  printf "%-12s " $n; launchctl print system/com.greatlakes.$n | awk '/^\tstate =/{print $3}'; done

# restart one (kills the whole process group, launchd restarts it)
sudo launchctl kickstart -k system/com.greatlakes.<name>

# stop / start one until next boot
sudo launchctl bootout system/com.greatlakes.<name>
sudo launchctl bootstrap system /Library/LaunchDaemons/com.greatlakes.<name>.plist

# logs
tail -f ~/llm/logs/launchd-<name>.log

# install / cut over / roll back
sudo /usr/bin/python3 studio/ops/boot-services-install.py
sudo /usr/bin/python3 studio/ops/boot-services-install.py --uninstall
```

Before restarting `claude` or `dispatch`, check nothing is mid-request:
`lsof -nP -iTCP:8091 -sTCP:ESTABLISHED`.

## Tailscale

The CLI otherwise finds a Tailscale.app socket first; always pass the daemon socket.

```sh
alias ts='/usr/local/bin/tailscale --socket=/var/run/tailscaled.socket'
ts status
ts funnel status
ts funnel --bg http://127.0.0.1:3000            # restore Funnel
ts up --hostname=great-lakes --accept-dns=false --advertise-exit-node
sudo launchctl kickstart -k system/com.tailscale.tailscaled
ts debug daemon-logs                            # no local log file
```

Node key expiry is disabled and the exit node is approved in the admin console.

Upgrade (no auto-update):

```sh
export GOTOOLCHAIN=auto            # needs a Go toolchain on PATH
go install tailscale.com/cmd/tailscale@latest tailscale.com/cmd/tailscaled@latest
sudo install -m 755 ~/go/bin/tailscale ~/go/bin/tailscaled /usr/local/bin/
sudo launchctl kickstart -k system/com.tailscale.tailscaled
go clean -cache -modcache
```

Fresh install from Tailscale.app: delete the old node in the admin console first (keeps the `great-lakes` name and the Funnel URL), then `sudo zsh studio/ops/tailscaled-install.sh`.

## Reboot test

```sh
sudo shutdown -r now      # restarts on its own; don't log in
ssh studio 'uptime; who'
curl -s -o /dev/null -w "%{http_code}\n" https://<studio>.<tailnet>.ts.net/health
```

All services and Funnel came back within ~20 s in testing.

## Gotchas

- `claude -p` works with the keychain locked (reads `~/.claude/.credentials.json`), so Claude Code models work with nobody logged in.
- `iogpu.wired_limit_mb` resets to 0 on reboot; the MLX server's own caps still apply.
- `serve-model.sh` watchdog: macOS `wc -l` pads with spaces, so `tail -n +$start` needs arithmetic expansion.
