# newton-blender

A Blender add-on that simulates cloth with [NeDO](https://zhoujingyu.com/nedo/) (Neural Deformable Optimizer) and the [Newton](https://github.com/newton-physics/newton) physics engine. Build the scene with ordinary Blender meshes, press **Live** to simulate while the timeline plays (and drag colliders around while it runs), or **Bake** the shot to a cache. It runs on the Apple GPU on a Mac and on CUDA on a Windows PC with an NVIDIA GPU.

This is an unofficial community project. It is not affiliated with or endorsed by NVIDIA, the Newton project, the NeDO authors, or the Blender Foundation.

![Three cloth layers drop onto Suzanne, who turns her head](docs/media/suzanne_nedo.gif)

*Three layers of cloth dropped onto Suzanne as she turns her head, simulated by NeDO on an M3 Pro (Metal) through the add-on and rendered with EEVEE. No layer passes through another in an audit of every 10th frame. The scene is [demo/suzanne_drape.py](demo/suzanne_drape.py).*

## What you get

- **Newton object types.** Mark meshes as **Cloth** or **Collider** in Properties > Physics > Newton. Colliders can be keyframed or rigged. Rigid and soft bodies are next.
- **Solvers.**

  | Solver | Mac | NVIDIA PC | Notes |
  |---|---|---|---|
  | NeDO | Metal, through [NeDO-Metal](https://github.com/eDeveloperOZ/NeDO-Metal) | CUDA, through the [official code](https://github.com/zhojyu/nedo) | Learned solver with cloth self-contact that keeps layers from passing through each other. The device picks the implementation |
  | Newton VBD | Metal (experimental) or CPU | CUDA or CPU | Newton's Vertex Block Descent cloth |

- **Live.** Press Live, then Play. Each frame is simulated as the timeline reaches it. Move a collider during playback and the cloth reacts. Stop keeps the take as a cache.
- **Bake.** The whole frame range is baked in the background, with progress in the status bar. The result plays back through a Mesh Cache modifier, so the rest of the modifier stack (Solidify, Subdivision) still applies.
- **Checks before running.** Open colliders, non-manifold cloth, and cloth that is too small or too coarse are reported in plain words, with what to do. **Make Collider** gives an open mesh a hidden, closed stand-in that follows it.

## Install

### Mac (Apple Silicon)

Needs macOS 14 or later, [uv](https://docs.astral.sh/uv/) (`brew install uv`) and Blender 4.2 or later.

```sh
git clone https://github.com/LUKE-hyungjin/newton-blender
cd newton-blender
scripts/setup_mac.sh
```

The script builds two environments under `.envs/`: NeDO-Metal, and Newton with [warp-metal](https://github.com/innate-inc/warp-metal). It then links the add-on into every Blender 4.2+ it finds and enables it. Re-running it is safe.

### Windows with an NVIDIA GPU

See [docs/windows-wsl2.md](docs/windows-wsl2.md). The native setup (`scripts/setup_windows_native.ps1`) is the simplest: it runs the official NeDO code with [triton-windows](https://pypi.org/project/triton-windows/) and was tested on an RTX A4000 with driver 553. The WSL2 setup (`scripts/setup_windows.ps1`) runs the official NeDO code on Linux exactly as its authors do; it was tested on the same PC with Ubuntu 24.04.

## Quick start

1. Open the 3D Viewport sidebar (N) and go to the **Newton** tab.
2. Under **Add**, set the sheet size and resolution, then press **Cloth**. About 2 cm between vertices works well.
3. Select an obstacle, for example the default cube or Suzanne, and press **Make Collider** under **Selected Objects**. Add a floor the same way.
4. In the box below, which counts the objects in the simulation, choose the solver and device. On a Mac that's **NeDO** + **Metal**; on an NVIDIA PC it's **NeDO** + **CUDA**.
5. Press **Live**, then Play. Or press **Bake**.

Solver, quality and cache settings are also in Properties > Scene > Newton World.

## How it works

Blender's own Python can't host torch, CUDA or Triton, so solvers run in a separate worker process with its own environment:

```
Blender add-on (addon/, GPL-3.0)  ──job folder / stdin-stdout──▶  worker (worker/, Apache-2.0)
  meshes, colliders per frame                                       NeDO-Metal │ official NeDO │ Newton
  ◀── cloth positions per frame ── Mesh Cache (PC2) or live mesh update
```

A bake writes the scene to a job folder (`worker/job.py`), runs `worker/run.py`, and attaches the result. Live keeps `worker/live.py` running and exchanges one frame at a time over pipes. On Windows the worker can run inside WSL2. **Run Elsewhere > Export Job** writes a job folder that another machine bakes with `worker/run.py`; set Device to the one that machine has.

NeDO always steps at the 300 Hz it was trained at. Frame rates that don't divide 300, such as 24 fps, alternate 12 and 13 steps per frame, and colliders are sampled at each step's own time.

## Against Blender's built-in Cloth

Same scenes, one Mac (M3 Pro). Bake time is the whole bake, and intersections come from a libigl audit of every 10th frame. Full method, every contender, the settings and how to rerun: [bench/compare_blender_cloth/RESULTS.md](bench/compare_blender_cloth/RESULTS.md).

| Scene | Blender Cloth, best setting | NeDO (Metal) |
|---|---|---|
| One sheet, 2,500 vertices, over a sphere | **6 s**, no intersections | 11 s, no intersections |
| Three layers (40 mm apart) over Suzanne turning her head | 61 s at quality 10, no intersections, but two layers slide off onto the floor | **28 s**, all three layers stay on, no layer passes through another; cloth touches into Suzanne in places (up to 51 triangle pairs) |
| One sheet, 10,000 vertices | 46 to 48 s, rippled | **21 s**, no intersections |

On a simple drape Blender is faster. NeDO helps with dense cloth and stacked layers. With Blender's default Self Collision (15 mm), which stacked cloth needs, the three-layer scene falls apart: the default distance acts over 30 mm, more than these sheets' 24 mm edges.

## Speed

| Machine | Scene | Time per frame |
|---|---|---|
| M3 Pro (Metal) | three layers, 5,300 vertices, NeDO bake | about 80 ms (10 iterations) |
| RTX A4000 (CUDA, Windows) | same job, official NeDO bake | 32 ms (10 iterations), 39 ms (20 iterations) |
| M3 Pro (Metal) | one sheet over Suzanne, NeDO Live in the Blender UI | 125 ms |
| RTX A4000 (CUDA, Windows) | same, NeDO Live in the Blender UI | 24 ms |

Live is interactive, not real time: at 60 fps a frame of motion takes about 7x longer to compute than to play on the M3 Pro, and about 1.4x on the RTX A4000.

## Limitations

- NeDO was trained on garments. It converges poorly on very small cloth (below about 0.3 m) and needs more iterations on very fine meshes.
- NeDO needs closed colliders. Make Collider adds a closed stand-in for open, non-deforming meshes. Open meshes that deform (rigged characters) must be closed by hand.
- NeDO keeps cloth vertices off colliders, but not the edges between them, so sharp collider features (a cube's edges, Suzanne's brows) can show through coarse cloth. Finer cloth or a slight Bevel on the collider helps.
- NeDO on a Mac depends on NeDO-Metal, and Newton on Metal depends on warp-metal. Both are community projects.
- The official NeDO release is the authors' "simplified implementation". Fractional frame rates such as 29.97 are not supported yet.

## Credits

- **NeDO**: Jingyu Zhou, Chenyang Zhou, Junjie Cao, Miles Macklin and Anka He Chen. [Paper](https://zhoujingyu.com/nedo.pdf), [code](https://github.com/zhojyu/nedo).
- **NeDO-Metal**: [eDeveloperOZ/NeDO-Metal](https://github.com/eDeveloperOZ/NeDO-Metal), the MLX and Metal port this add-on uses on Macs.
- **Newton**: [newton-physics/newton](https://github.com/newton-physics/newton), built on [NVIDIA Warp](https://github.com/NVIDIA/warp). **warp-metal**: [innate-inc/warp-metal](https://github.com/innate-inc/warp-metal).

## License

The add-on (`addon/newton_blender/`) is GPL-3.0-or-later, as Blender requires. Everything else is Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party solvers are downloaded by the setup scripts and keep their own licenses.
