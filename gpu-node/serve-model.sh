#!/bin/bash
# Serve Inkling 2 Mini for the studio dispatcher (:8080). A30_HOST is the address to bind: the node's
# tailnet IP so the dispatcher can reach it (default loopback).
# The API key in ~/llm/a30.key keeps other tailnet devices from bypassing the dispatch queue.
B=$HOME/llm/bin
export LD_LIBRARY_PATH=$B/llama-b12853:$B/cudart-llama-b12853-bin-ubuntu-cuda-12.8-x64
exec $B/llama-b12853/llama-server \
  -m $HOME/llm/models/Inkling-2-Mini-UD-Q4_K_M.gguf --alias inkling-2-mini \
  -ngl 99 -c ${A30_CTX:-32768} --parallel ${A30_SLOTS:-1} --jinja \
  --host ${A30_HOST:-127.0.0.1} --port 8090 --api-key-file $HOME/llm/a30.key
