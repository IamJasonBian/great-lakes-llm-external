#!/bin/bash
# Laptop mode: ensure the Open Terminal tunnel to the GPU node is up, then run the console on 127.0.0.1:9310.
# A30_CONSOLE_SSH is the node's ssh alias (default a30); the tunnel maps 127.0.0.1:18000 -> node 127.0.0.1:8000.
set -euo pipefail
cd "$(dirname "$0")"
NODE=${A30_CONSOLE_SSH:-a30}
if ! curl -s -m 3 -o /dev/null http://127.0.0.1:18000/openapi.json; then
  echo "tunnel down; opening 127.0.0.1:18000 -> $NODE:8000"
  ssh -fN -o BatchMode=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 "$NODE"
fi
exec uv run server.py
