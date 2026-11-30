#!/bin/bash
# Install the GPU node from this checkout: scripts and the console into ~/llm, units into systemd --user.
# Run on the node. Then: ./fetch.sh once for llama.cpp and the model; write the env files from config/.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(dirname "$here")
dest=${LLM_HOME:-$HOME/llm}
mkdir -p "$dest"/{bin,models,logs,archive,console} ~/.config/systemd/user
install -m 755 "$here"/*.sh "$here"/heartbeat.py "$here"/model-resume.py "$dest"/
install -m 644 "$repo"/console/{server.py,index.html,history.js} "$dest"/console/
install -m 644 "$here"/systemd/* ~/.config/systemd/user/
systemctl --user daemon-reload
echo "installed into $dest; enable with:"
echo "  systemctl --user enable --now a30-model a30-console a30-heartbeat a30-model-resume.timer a30-archive-logs.timer"
