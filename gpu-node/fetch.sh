#!/bin/bash
# Downloads llama.cpp b12853 (CUDA 12.8 build + runtime libs) and the Inkling 2 Mini mainline GGUF.
set -euo pipefail
cd "${LLM_HOME:-$HOME/llm}"; mkdir -p bin models
R=https://github.com/ggml-org/llama.cpp/releases/download/b12853
for f in llama-b12853-bin-ubuntu-cuda-12.8-x64.tar.gz cudart-llama-b12853-bin-ubuntu-cuda-12.8-x64.tar.gz; do
  curl -fL -C - --retry 5 -o "bin/$f" "$R/$f"
  tar -xzf "bin/$f" -C bin
done
curl -fL -C - --retry 5 -o models/Inkling-2-Mini-UD-Q4_K_M.gguf.part \
  "https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/resolve/main/Mainline_Support/Inkling-2-Mini-UD-Q4_K_M.gguf_file"
mv models/Inkling-2-Mini-UD-Q4_K_M.gguf.part models/Inkling-2-Mini-UD-Q4_K_M.gguf
echo FETCH_DONE
