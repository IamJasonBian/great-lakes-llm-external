#!/bin/zsh
# Keep the 15 s health poller writing $LLM_LOGS/health.log.
source "$(dirname "$0")/../env.sh"
while true; do $PY "$R/status/health_log.py" >> "$LOGS/health-poller.err" 2>&1; sleep 5; done
