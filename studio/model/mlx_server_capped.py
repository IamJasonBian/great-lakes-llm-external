"""Run mlx_lm.server with memory caps so macOS keeps enough RAM to stay usable.

mlx-lm wires the GPU's max recommended working set (= iogpu.wired_limit_mb, now
56 GiB of 64). Wired pages can't be compressed or swapped, which starved
WindowServer. Cap wired memory at WIRED_GIB, keep MLX's total under MEMORY_GIB,
and keep the freed-buffer cache small. All other args pass through to mlx_lm.server.
"""
import os
import sys

import mlx.core as mx
import mlx_lm.generate
import mlx_lm.server
import mlx_lm.utils

GIB = 2**30
WIRED = int(float(os.environ.get("MLX_WIRED_GIB", "47")) * GIB)
MEMORY = int(float(os.environ.get("MLX_MEMORY_GIB", "52")) * GIB)
CACHE = int(float(os.environ.get("MLX_CACHE_GIB", "1")) * GIB)


def capped_wired_limit():
    """Wire at most WIRED bytes instead of the full recommended working set."""
    return mx.set_wired_limit(WIRED)


for mod in (mlx_lm.utils, mlx_lm.generate, mlx_lm.server):
    if hasattr(mod, "maybe_set_recommended_wired_limit"):
        mod.maybe_set_recommended_wired_limit = capped_wired_limit

mx.set_memory_limit(MEMORY)
mx.set_cache_limit(CACHE)
print(f"mlx caps: wired={WIRED / GIB:.0f}GiB memory={MEMORY / GIB:.0f}GiB cache={CACHE / GIB:.0f}GiB", flush=True)

sys.argv[0] = "mlx_lm.server"
mlx_lm.server.main()
