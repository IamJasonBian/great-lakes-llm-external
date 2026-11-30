#!/bin/zsh
# Follow the model, web UI and health logs in one Terminal window.
source "$(dirname "$0")/../env.sh"
printf "\e]0;great-lakes logs\a"
tail -F "$LOGS/mlx-server.log" "$LOGS/webui.log" "$LOGS/health.log" "$LOGS/dispatch.log" | grep --line-buffered -v -E "Prompt processing progress|GET /health"
