#!/bin/zsh
# Keep the Claude Code OpenAI-compatible wrapper (:8091) running.
# CLAUDE_TOKEN_FILE holds a long-lived token from `claude setup-token` (mode 600); else the keychain login is used.
source "$(dirname "$0")/../env.sh"
TOKEN_FILE=${CLAUDE_TOKEN_FILE:-$HOME/.claude/oauth-token}
[ -s "$TOKEN_FILE" ] && export CLAUDE_CODE_OAUTH_TOKEN=$(<"$TOKEN_FILE")
while true; do $PY "$R/claude/claude_wrapper.py" >> "$LOGS/claude-wrapper.log" 2>&1; sleep 2; done
