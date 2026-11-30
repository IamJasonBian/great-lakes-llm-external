#!/bin/zsh
# Keep the fair dispatcher (:8080 -> local MLX :8090, plus a GPU node when A30_UPSTREAM is set) running.
# The env file (see config/studio.env.example) sets A30_UPSTREAM, A30_MODELS, A30_SLOTS, A30_API_KEY.
source "$(dirname "$0")/../env.sh"
while true; do $PY "$R/dispatch/dispatch.py" >> "$LOGS/dispatch.log" 2>&1; sleep 2; done
