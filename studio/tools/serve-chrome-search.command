#!/bin/zsh
# Chromium-backed web search for Open WebUI (:8094). Started via `open` so Chromium windows can appear on screen.
# CHROME_VENV is a venv with playwright installed (default: studio/tools/.venv).
source "$(dirname "$0")/../env.sh"
printf "\e]0;chrome-search :8094\a"
VENV=${CHROME_VENV:-$R/tools/.venv}
while true; do "$VENV/bin/python" "$R/tools/chrome_search.py" 2>&1 | tee -a "$LOGS/chrome-search.log"; sleep 2; done
