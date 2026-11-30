#!/bin/zsh
source "$(dirname "$0")/../env.sh"
# Supervise the local MLX model on 127.0.0.1:8090 (dispatch.py fronts it on :8080).
# mlx_lm.server keeps HTTP up after its generation thread dies (e.g. Metal OOM) and
# 404s every request forever, so restart it whenever that line appears.
MODEL=${MODEL:-ornith-ai/Ornith-1.5-35B-A3B-MLX-4bit}
export MLX_WIRED_GIB=${MLX_WIRED_GIB:-26} MLX_MEMORY_GIB=${MLX_MEMORY_GIB:-34} MLX_CACHE_GIB=${MLX_CACHE_GIB:-1}
LOG=$LOGS/mlx-server.log
MLX_PY=${MLX_PYTHON:-$HOME/.local/share/uv/tools/mlx-lm/bin/python}
while true; do
  echo "=== supervisor: starting server $MODEL $(date "+%F %T") ===" >> $LOG
  "$MLX_PY" "$R/model/mlx_server_capped.py" --model $MODEL --host 127.0.0.1 --port 8090 \
    --max-tokens 16384 --prefill-step-size 2048 --prompt-cache-size 4 --prompt-cache-bytes 4000000000 >> $LOG 2>&1 &
  srv=$!
  start=$(( $(wc -l < $LOG) + 1 ))
  while kill -0 $srv 2>/dev/null; do
    if tail -n +$start $LOG | grep -q "generation thread died:"; then
      echo "=== supervisor: generation thread died, restarting $(date "+%F %T") ===" >> $LOG
      kill $srv; sleep 5; kill -9 $srv 2>/dev/null
    fi
    sleep 3
  done
  sleep 2
done
