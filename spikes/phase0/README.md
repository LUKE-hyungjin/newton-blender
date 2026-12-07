# Phase 0 spikes

These are throwaway scripts that answer four questions before the real build. Measured on 2026-12-07 on an M3 Pro running Blender 4.5.5 LTS (Python 3.11.11, numpy 1.26.4).

## 1. Does Newton run inside Blender?

Yes. `newton==1.8.0` and `warp-lang==1.20.0` are installed with `uv pip install --target .blender_site` and appended to `sys.path`. Blender's own numpy is used. `check_import.py` prints the versions.

`newton==1.9.0rc1` (requires warp-lang>=1.19) also works. The same bake runs at 307 ms per frame median. The numbers differ slightly from 1.8 (max edge stretch 1.050 vs 1.047), as expected from solver changes between releases.

## 2. Can a Blender mesh be simulated with Newton and played back in Blender?

Yes. `bake_vbd_drape.py` builds a 49x49 grid and a sphere in Blender and runs `SolverVBD` on the CPU for 120 frames (10 substeps, 10 iterations each). It writes a PC2 file and attaches it with a Mesh Cache modifier.

| Measure | Value |
| --- | --- |
| Mesh | 2401 vertices, 4608 triangles |
| Frame time after warm-up | 297 ms median (283–339, n=115) |
| First frame, cold Warp kernel cache | 16.6 s |
| First frame, warm cache | 0.3 s |
| Determinism | Two runs gave bit-identical PC2 files |
| Mesh Cache playback | Checked against renders made with `render_frames.py` |
| Contact with sphere and floor | Cloth stays 0.3077 m from the centre of the 0.3 m sphere and above the floor |

Warp's CPU backend uses one core: CPU time was 54 s against 55 s of wall time.

`npz_to_blend.py` turns any `positions[F,N,3]` and `triangles[T,3]` npz into a `.blend` with a PC2 cache. Mesh Cache needs `frame_start = 1`, or the last frame falls off the end of the cache.

## 3. Do the official NeDO weights work on a user-made sheet? (`nedo/`)

They run on the CPU after `cpu.patch` against zhojyu/nedo @ `d858433`, which uses plain PyTorch, skips Triton, and disables CUDA graphs.

The test sheet hangs from two pinned corners with no contact, h = 1/300 s. Each cell is the median over all steps of (gradient norm after K iterations) / (gradient norm before):

| Sheet | K=5 | K=20 |
| --- | --- | --- |
| 1 m, 2.5k vertices | 0.27 | 0.010 |
| 1 m, 10k vertices | 0.33 | 0.074 |
| 0.1 m | 0.45 | 0.44 (stalls) |
| 5 m | 0.22 | 0.005 |

What this means for the build:
- The weights are scale-sensitive. The 0.1 m sheet ends up 0.5 to 1.0 sheet lengths away from the converged reference.
- Higher resolution needs more iterations.
- On the CPU the network takes about 82% of each iteration: 2.2 ms of 2.7 ms at 2.5k vertices. A frame at K=5 costs about 70 ms for 2.5k vertices and 240 ms for 10k.
- Self-contact detection in the official code is Triton-only, so it is not available on the CPU.

## 4. Does Metal work? (`metal/`)

Experimentally, yes, using innate-inc/warp-metal 1.17.0.3 with warp-lang 1.17.0 and newton 1.8.0. Both VBD and XPBD run on `metal:0`.

VBD needs `newton-1.8.0-metal-nextafter.patch` once a collider is present. Metal cannot link `__builtin_nextafterf`, which is used in `interval_arithmetic.py`.

64x64 cloth, median ms per frame:

| Scene | CPU | Metal with graph capture |
| --- | --- | --- |
| VBD, pinned | 772 | 23 |
| VBD, pinned, self-contact | 1610 | 77 |
| VBD, sphere | 875 | 31 |
| XPBD, sphere | 124 | 14 |

The CPU numbers ran alongside the NeDO spike, so they are pessimistic.

Correctness:
- Metal VBD is deterministic. It differs from the CPU by up to 7.7 cm after 60 frames, starting from float rounding.
- Metal XPBD and Metal VBD with self-contact are not deterministic from run to run.
- XPBD diverges at a realistic cloth density (0.2 kg/m²) on both CPU and Metal, in newton 1.8.0. This has not been checked on Newton main.
