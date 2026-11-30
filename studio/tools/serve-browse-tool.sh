#!/bin/zsh
# Keep the Browser OpenAPI tool server (:8093, for Open WebUI) running.
source "$(dirname "$0")/../env.sh"
while true; do $PY "$R/tools/browse_tool.py" >> "$LOGS/browse-tool.log" 2>&1; sleep 2; done
