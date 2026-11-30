# Sourced by every studio/*/serve-*.sh script: repo root, log dir and the optional env file.
R=$(cd "$(dirname "${(%):-%x}")/.." && pwd)
LOGS=${LLM_LOGS:-$HOME/llm/logs}; mkdir -p "$LOGS"
ENV_FILE=${LLM_ENV:-$HOME/.config/great-lakes/studio.env}
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }
PY=${PYTHON:-/usr/bin/python3}
