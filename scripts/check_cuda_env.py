# SPDX-License-Identifier: Apache-2.0
"""Check a CUDA solver environment end to end: torch sees the GPU, a Triton kernel compiles and runs, Warp and
Newton load, and the official NeDO code bakes a tiny job with self-contact.

python scripts/check_cuda_env.py <NEDO_ROOT>
"""

import os
import pathlib
import subprocess
import sys
import tempfile

import torch
import triton
import triton.language as tl
import warp as wp

import newton

assert torch.cuda.is_available(), "torch cannot see the GPU"
print("torch", torch.__version__, "on", torch.cuda.get_device_name(0))


@triton.jit
def add(x, y, out, n, block: tl.constexpr):
    i = tl.program_id(0) * block + tl.arange(0, block)
    mask = i < n
    tl.store(out + i, tl.load(x + i, mask=mask) + tl.load(y + i, mask=mask), mask=mask)


x, y = torch.rand(1000, device="cuda"), torch.rand(1000, device="cuda")
out = torch.empty_like(x)
add[(4,)](x, y, out, 1000, block=256)
assert torch.allclose(out, x + y), "Triton kernel gave a wrong result"
print("triton", triton.__version__, "kernel ok")
wp.init()
print("warp", wp.__version__, [str(d) for d in wp.get_devices()], "| newton", newton.__version__)

repo = pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    job = pathlib.Path(tmp) / "job"
    subprocess.run([sys.executable, str(repo / "worker" / "make_test_job.py"), str(job), "nedo_official", "cuda", "10", "2", "41"], check=True)
    env = dict(os.environ, NEDO_ROOT=sys.argv[1])
    subprocess.run([sys.executable, str(repo / "worker" / "run.py"), str(job)], check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    progress = (job / "progress.json").read_text()
    assert '"done"' in progress, progress
    print("official NeDO bake with self-contact ok:", progress)
