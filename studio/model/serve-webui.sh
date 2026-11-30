#!/bin/zsh
# Open WebUI on 127.0.0.1:3000, backed by the dispatcher (OpenAI-compatible).
source "$(dirname "$0")/../env.sh"
export DATA_DIR=${WEBUI_DATA_DIR:-$HOME/llm/open-webui}
export OPENAI_API_BASE_URL=${OPENAI_API_BASE_URL:-http://127.0.0.1:8080/v1}
export OPENAI_API_KEY=${OPENAI_API_KEY:-local}
export ENABLE_OLLAMA_API=false
export BYPASS_MODEL_ACCESS_CONTROL=true  # every user sees every model, incl. ones added later
export WEBUI_SECRET_KEY_FILE=$DATA_DIR/.secret
mkdir -p "$DATA_DIR"
exec ${OPEN_WEBUI_BIN:-open-webui} serve --host 127.0.0.1 --port 3000
