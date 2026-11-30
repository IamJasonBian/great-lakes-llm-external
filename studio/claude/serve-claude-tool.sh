#!/bin/zsh
# Keep the Claude Code OpenAPI tool server (:8092, for Open WebUI) running.
source "$(dirname "$0")/../env.sh"
TOKEN_FILE=${CLAUDE_TOKEN_FILE:-$HOME/.claude/oauth-token}
[ -s "$TOKEN_FILE" ] && export CLAUDE_CODE_OAUTH_TOKEN=$(<"$TOKEN_FILE")
while true; do $PY "$R/claude/claude_tool.py" >> "$LOGS/claude-tool.log" 2>&1; sleep 2; done
