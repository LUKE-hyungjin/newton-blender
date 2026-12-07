# Blender Cloth against NeDO and Newton VBD

Measured on 2026-12-07 on one Mac. Each scene was baked with Blender's built-in Cloth and with the add-on's NeDO (Apple GPU) and Newton VBD solvers. The numbers below come from `results.json`, and one command reruns everything (see [Rerun](#rerun)).

## Verdict

The add-on does not beat Blender Cloth on a simple drape. NeDO beats it on dense cloth, on both time and intersections. On stacked layers over a moving collider, NeDO is 2.2 times faster and keeps the layers apart, but it cuts into Suzanne, and Blender's slower quality 10 run does not.

| Scene | Blender's best | NeDO |
| --- | --- | --- |
| A: one sheet, 2,500 vertices | Quality 5, 5 mm self distance: 6 s, no intersections | 12 s, no intersections |
| B: three layers, Suzanne turns | Quality 10, 5 mm self distance: 61 s, no intersections, 14 mm off Suzanne | 27 s, no cloth-cloth intersections, 620 cloth-Suzanne triangle pairs |
| C: one sheet, 10,000 vertices | Quality 5, 5 mm self distance: 45 s, 19 self pairs, rippled surface | 21 s, no intersections |

- Scene A. Blender at default quality, with Self Collision on at 5 mm, bakes in half NeDO's time with no intersections. At pure defaults Blender is faster still (5 s), but the sheet passes through itself (1,593 triangle pairs).
- Scene B. NeDO is 2.2 times faster than the only Blender setup that survives the head turn. Blender's defaults explode, and quality 5 at 5 mm drags the layers through Suzanne when she turns. Blender quality 10 is the only result with zero intersections of every kind, but it keeps 14 mm off Suzanne.
- Scene C. NeDO is the fastest and the only result with zero intersections. Blender quality 10 has 1 self pair, but it takes 6.7 times as long, crinkles, and slides off the sphere.
- Newton VBD is never the best. It is slower than NeDO in every scene, leaves 12 to 66 self-intersecting pairs, and ends 8 to 10 mm inside Suzanne.

## Machine and versions

- Apple M3 Pro, 12 CPU cores, 18 GPU cores, 36 GB, macOS 26.5.2.
- Blender 5.3.0 (hash 02f0899d78e3).
- NeDO: NeDO-Metal at `6322482`, MLX 0.32.5, Warp 1.18.0 (CPU collision detection).
- Newton VBD: Newton 1.8.0, Warp 1.17.0, warp-metal 1.17.0.3, with `patches/newton-1.8.0-metal-nextafter.patch`.
- The add-on was at `f80603c` or `d6a85ca` during the bakes. The only change between them hides XPBD from the solver menu.
- Before the runs the load average was about 2.9 from desktop apps (window server, terminals, an idle Blender window). They kept running. Bakes ran one at a time.

## Contenders

| Name | Solver | Settings |
| --- | --- | --- |
| `blender_q5` | Blender Cloth | Every default: quality 5, 0.3 kg per vertex, tension and compression 15, shear 5, bending 0.5, collision distance 15 mm, collision quality 2. Self Collision (default 15 mm) only in scene B. Colliders have Blender's Collision modifier (outer thickness 20 mm). |
| `blender_q5_self5mm` | Blender Cloth | `blender_q5`, with Self Collision on in every scene at a 5 mm distance. |
| `blender_q10` | Blender Cloth | Quality 10, collision quality 5, Self Collision on in every scene at a 5 mm distance. |
| `nedo_metal` | Add-on, NeDO (Apple GPU) | Device Metal, 20 iterations, 300 Hz steps, self contact always on. |
| `newton_vbd` | Add-on, Newton VBD | Device Metal, 5 substeps, 20 iterations, self contact on. |

The kickoff asked for two Blender runs, defaults and quality 10. Two Blender settings differ from that request:

- Self Collision at the default 15 mm distance exploded in every scene. A first full run used quality 10, collision quality 5, and the default distance. The cloth flew 4 to 34 m from the scene center in scenes A, B, and C, and the scene C bake took 3,433 s. On scene A at quality 5, Impulse Clamping set to 2 did not change the result, and a 5 mm distance fixed it. So both runs with Self Collision everywhere use 5 mm, which is close to NeDO's 2 mm cloth contact distance and VBD's 4 mm.
- `blender_q5_self5mm` was added after that finding. It is the fix a Blender user would most likely try first: keep the default quality and lower the self distance.

## Scenes

The scenes are built from nothing by `scene.py`, the same way for every contender.

- A: one 1 m grid with 50 by 50 vertices (2,500), 0.75 m up, dropped onto a UV sphere (radius 0.3 m) on a 3 m floor plane. 120 frames at 60 fps.
- B: three 1 m grids with 42 by 42 vertices (1,764 each), rotated 0, 25, and 50 degrees, 12 mm apart. They drop onto Suzanne (size 0.6, one Subdivision level) on the floor plane. Suzanne turns 75 degrees between frames 91 and 181. 180 frames at 60 fps.
- C: scene A with 100 by 100 vertices (10,000).

NeDO and VBD collide with the closed stand-ins that the add-on's Make Collider builds for the open floor plane and for Suzanne. The sphere is closed, so it collides directly. Blender Cloth collides with the original meshes. In scene B, Blender gets the three sheets as one object, so Self Collision also covers sheet against sheet. NeDO and VBD get three Cloth objects.

## Method

- Bake time is the wall time of the bake call. For Blender, it is `bpy.ops.ptcache.bake` on the cloth's point cache. For the add-on, it is `bpy.ops.newton.bake(wait=True)`. That call also exports the collider frames, starts the worker process, imports the solver, builds the model, and loads the result back.
- `ms/frame` is the mean of the two timed bakes divided by the frame count. `Steady ms/frame` comes from the worker's progress file, from its first frame to its last, so it leaves out start-up. For Blender, which has no start-up, it equals `ms/frame`. `CPU cores busy` is CPU time over wall time, for the Blender process or for the add-on's worker process.
- The first run of every contender ("cold") uses an empty Warp kernel cache. The add-on solvers are then timed on two more runs, which go in opposite contender orders. Blender compiles nothing, so its cold run is the first of its two timed runs.
- macOS keeps its own cache of compiled Metal shaders, and this bench does not clear it. The first VBD bake of the session took 37.8 s on scene A, with 21.3 s before the first frame. That was one run. Its Metal modules took 4.5 to 5.8 s each to load, against 0.1 to 0.5 s in the later cold runs, so the cold runs here still had that cache.
- `audit.py` counts penetrations on every 10th frame and the last, with the same libigl CGAL calls as `spikes/nedo_metal/audit.py`. Every contender is scored against the colliders as the user sees them: the sphere or the subdivided Suzanne, and the floor as a closed box whose top is the plane. Both timed runs are audited.
- Stretch is the last-frame length over the rest length of every triangle edge.
- `Farthest vertex` is the largest horizontal distance from the scene center of any cloth vertex at the last frame. A sheet that stays on the collider ends under 0.71 m. A larger value means the cloth flew or slid off.
- `End clearance to body` is the smallest signed distance from a cloth vertex to the sphere or Suzanne at the last frame. A negative value is inside.

## Results

In the penetration tables each cell is the most found in one audited frame, followed by the number of frames that had any. Where the two timed runs differ, the table shows both values.

### Scene A: one sheet, 2,500 vertices, onto a sphere

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 5.3 | 5.3, 5.5 | 45 | 44 to 46 | - | 7.0 |
| blender_q5_self5mm | 6.2 | 6.2, 5.9 | 51 | 50 to 52 | - | 6.7 |
| blender_q10 | 12.9 | 12.9, 13.0 | 108 | 107 to 108 | - | 8.2 |
| nedo_metal | 13.0 | 12.2, 11.7 | 100 | 93 to 98 | 0.6 to 0.6 | 0.4 |
| newton_vbd | 22.3 | 19.4, 19.4 | 162 | 131 to 132 | 3.0 to 3.1 | 0.5 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 1593 (11) | 0 (0) | 0 (0) | 0 (0) | 1.042, 1.041 | 1.190, 1.169 | 0.38 | 31 |
| blender_q5_self5mm | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.045, 1.043 | 1.194 | 0.41, 0.40 | 30 |
| blender_q10 | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.021 | 1.055 | 0.41 | 32 |
| nedo_metal | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.050, 1.051 | 1.064, 1.062 | 0.40 | 5 |
| newton_vbd | 12 (10), 29 (10) | 0 (0) | 0 (0) | 0 (0) | 1.021, 1.020 | 1.056, 1.052 | 0.41 | 3, 4 |

Render, frames 60 and 120: `out/compare_blender_cloth/side_by_side_A.png`.

### Scene B: three layers onto Suzanne, who turns

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 100.3 | 100.3, 100.8 | 558 | 557 to 560 | - | 4.0 |
| blender_q5_self5mm | 36.9 | 36.9, 37.2 | 206 | 205 to 207 | - | 4.9 |
| blender_q10 | 60.8 | 60.8, 61.4 | 339 | 338 to 341 | - | 6.2 |
| nedo_metal | 28.2 | 27.1, 27.3 | 151 | 147 to 148 | 0.7 to 0.7 | 0.3 |
| newton_vbd | 43.8 | 40.5, 40.7 | 226 | 196 to 197 | 4.8 to 4.8 | 0.3 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 10 (13) | 0 (0) | 32 (2) | 3 (1) | 1.478 | 1.688 | 1.75 | 356 |
| blender_q5_self5mm | 1157 (17) | 915 (17) | 957 (17) | 160 (17) | 1.758 | 6.483 | 1.02 | -13 |
| blender_q10 | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.033 | 1.731 | 0.57 | 14 |
| nedo_metal | 0 (0) | 0 (0) | 620 (17) | 2 (2) | 1.049 | 1.137 | 0.52 | 1 |
| newton_vbd | 22 (16), 24 (16) | 0 (0) | 163 (17), 113 (17) | 10 (10), 4 (14) | 1.027, 1.024 | 1.151, 1.108 | 0.53 | -10, -8 |

`blender_q5` has low counts here because its layers exploded and left Suzanne early: they end up to 1.75 m from the center. `blender_q5_self5mm` drapes cleanly until frame 90. Then the head turn drags the layers through Suzanne.

Render, frames 90 and 180: `out/compare_blender_cloth/side_by_side_B.png`.

### Scene C: one sheet, 10,000 vertices, onto a sphere

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 25.4 | 25.4, 25.3 | 211 | 211 to 212 | - | 5.2 |
| blender_q5_self5mm | 47.0 | 47.0, 44.0 | 379 | 367 to 392 | - | 5.0 |
| blender_q10 | 142.3 | 142.3, 141.5 | 1182 | 1179 to 1186 | - | 5.3 |
| nedo_metal | 24.2 | 21.1, 21.0 | 175 | 170 to 171 | 0.7 to 0.7 | 0.3 |
| newton_vbd | 39.4 | 29.0, 29.1 | 242 | 202 to 203 | 4.3 to 4.3 | 0.4 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 3655 (12) | 0 (0) | 0 (0) | 0 (0) | 1.038 | 1.183 | 0.36 | 29 |
| blender_q5_self5mm | 19 (3) | 0 (0) | 0 (0) | 0 (0) | 1.101 | 1.276 | 0.36 | 28 |
| blender_q10 | 1 (2) | 0 (0) | 0 (0) | 0 (0) | 1.180 | 1.297 | 0.49 | 31 |
| nedo_metal | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.048 | 1.062, 1.063 | 0.38 | 5 |
| newton_vbd | 54 (10), 66 (10) | 0 (0) | 0 (0) | 0 (0) | 1.046 | 1.070, 1.069 | 0.37 | 4 |

`blender_q5_self5mm` and `blender_q10` leave a rippled surface on this mesh, which shows in their stretch. `blender_q10` also slides off the sphere.

Render, frames 60 and 120: `out/compare_blender_cloth/side_by_side_C.png`.

## What is and isn't comparable

- The materials differ. NeDO uses a material learned from garment data, and it has no stiffness or mass setting. VBD uses the add-on's fixed parameters (0.2 kg/m², `tri_ke` 1000). Blender uses springs with a mass per vertex, so its 2,500-vertex sheet weighs 750 kg and its 10,000-vertex sheet weighs 3,000 kg, with the same spring stiffness. The sheets are not the same cloth. Stretch shows how far each model lets edges grow, not accuracy against one real fabric.
- The hardware differs. Blender Cloth runs on CPU threads, with 4 to 8 of the 12 cores busy. NeDO and VBD run on the 18-core GPU, and their workers keep 0.3 to 0.5 CPU cores busy. NeDO-Metal also runs collision detection on 4 CPU threads with Warp. A faster CPU helps Blender, and a larger GPU helps the add-on.
- The contact gap differs. Blender stops cloth about 30 mm from the sphere (15 mm collision distance plus the collider's 20 mm outer thickness), and the gap is visible. So Blender's zero collider pairs come with a gap that NeDO (5 mm) and VBD (3 to 4 mm) do not leave.
- The colliders differ. NeDO and VBD collide with voxel stand-ins, and Blender with the original meshes. All contenders are scored against the original meshes. The NeDO-Metal README traces the same kind of cloth-Suzanne pairs to Suzanne's features cutting between cloth vertices, because NeDO's body contact acts on cloth vertices only.
- The step rate is 300 Hz everywhere except Blender quality 10 (600 Hz). Blender quality 5 at 60 fps takes 5 steps per frame, NeDO always steps at 300 Hz, and VBD runs 5 substeps per frame.
- The add-on's time includes 0.6 to 4.8 s of start-up per bake (worker process, imports, model build) that Blender does not pay. `Steady ms/frame` leaves it out.
- Repeatability differs. At the last frame, the two timed runs differ by up to 11 cm for VBD and up to 9 cm for NeDO. Blender's runs differ by 2 to 5 cm in scene A and not at all in B and C. Blender's and NeDO's penetration counts match across runs, and VBD's do not.

## What limits each number

- Blender Cloth is CPU-bound, with 4 to 8 cores busy. Self Collision is the largest cost: scene C takes 25 s without it and 45 s with it at quality 5.
- NeDO's steady time goes from 93 to 98 ms/frame at 2,500 vertices to 170 ms/frame at 10,000. That is 1.8 times the time for 4 times the vertices. Inferred, not profiled: a fixed cost per iteration dominates, since each frame runs 5 steps of 20 network iterations.
- VBD's steady time goes from 131 to 202 ms/frame for the same change, 1.5 times. Inferred, not profiled: kernel launches dominate, plus the backend's copy of collider positions through NumPy on every substep.

## Rerun

You need the environments from `scripts/setup_mac.sh`, the add-on linked as the extension `bl_ext.user_default.newton_blender`, the NeDO-Metal environment with libigl from `spikes/nedo_metal/README.md`, and `ffmpeg`. Set `BLENDER` if Blender is not at `/Applications/Blender-5.3.app`.

From the repository root, run:

```sh
spikes/nedo_metal/vendor/.venv/bin/python bench/compare_blender_cloth/run.py
```

The run takes about 25 minutes. It writes `results.json` here and the runs, logs, renders, and `tables.md` to `out/compare_blender_cloth/`. Use `--scenes` and `--contenders` to run a subset, `--resume` to keep finished bakes, and `--skip-bake` to audit and render the bakes already there.

- `scene.py` builds the scenes and bakes, writes the reference colliders, and renders, inside Blender.
- `audit.py` scores one bake.
- `run.py` runs everything in order and writes the tables.
