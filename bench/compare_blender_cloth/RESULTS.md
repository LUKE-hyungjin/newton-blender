# Blender Cloth against NeDO and Newton VBD

Measured on 2026-12-07 on one Mac. Each scene was baked with Blender's built-in Cloth and with the add-on's NeDO (Apple GPU) and Newton VBD solvers. The numbers below come from `results.json`, and one command reruns everything (see [Rerun](#rerun)).

## Verdict

The add-on does not beat Blender Cloth on a simple drape. NeDO is the fastest result with no intersections on dense cloth. On stacked layers over a moving collider, NeDO is 2.2 times faster than the only Blender setup that keeps the layers clean, and it keeps every layer on Suzanne, but it still cuts into her a little and that Blender setup does not.

| Scene | Blender's best | NeDO |
| --- | --- | --- |
| A: one sheet, 2,500 vertices | Quality 5, 5 mm self distance: 6.0 to 6.1 s, no intersections | 11.0 to 11.2 s, no intersections |
| B: three layers, Suzanne turns | Quality 10, 5 mm self distance: 59.2 to 62.7 s, 2 self pairs in 2 of 19 audited frames, none with Suzanne, 34 mm off her at the end. The top two sheets slide off her onto the floor during the turn. | 28.1 to 28.4 s, no cloth-cloth pairs, up to 51 cloth-Suzanne triangle pairs (23 at the end), no cloth vertex inside her, all three layers stay on her |
| C: one sheet, 10,000 vertices | Quality 5, 5 mm self distance: 45.9 to 48.2 s, 19 self pairs, rippled surface | 20.8 to 21.2 s, no intersections |

What NeDO still wins, from these numbers:

- Scene B. Fastest of all five contenders, 2.2 times faster than Blender quality 10 (mean of the two timed bakes, 28.3 s against 61.0 s). The only contender with zero cloth-cloth pairs in every audited frame. It does not win on contact with Suzanne: Blender quality 10 and Newton VBD both have zero cloth-Suzanne pairs.
- Scene C. Fastest, and the only result with zero intersections. Blender at defaults is only 1.2 times slower (24.7 to 25.1 s), but its sheet passes through itself (3,655 pairs). Against Blender quality 5 at 5 mm, NeDO is 2.2 times faster.
- Scene A. Nothing. Blender at quality 5 with a 5 mm self distance is 1.8 times faster with the same zero counts.

Blender at defaults, with Self Collision on as multi-layer cloth needs, does not survive scene B even with the layers 40 mm apart. Its default 15 mm self distance acts over 30 mm, which is more than the 24 mm edges of each sheet, so it fights each sheet's own neighboring vertices (see [First run](#first-run)). The layers pile up 65 to 150 mm apart over Suzanne, two sheets slide off during the turn and fall through the floor plane, the cloth ends up to 2.94 m from the center with 247 cloth-Suzanne pairs and edges stretched up to 2.64 times, and the bake is the slowest Blender run at 92 to 95 s.

Newton VBD is never the best. It is slower than NeDO in every scene and leaves 18 to 48 self-intersecting pairs. In scene B it now has no cloth-Suzanne pairs, but it takes 114 to 117 s.

## First run

The first version of this page stacked the scene B sheets 12 mm apart. Blender's self collision pushes apart cloth closer than twice its self distance, 30 mm at the default 15 mm. So Blender's default run pushed the layers apart in free fall and exploded from the first frames. That was real, but it was not a fair test of the defaults. A rerun at 20 mm did the same: the gap between the layers grew from 20 mm to 27, 34 and 41 mm over frames 1 to 3. Short probes of the first 12 frames pushed the layers apart at 25 and 29 mm and left them alone at 31 and 40 mm. This run uses 40 mm.

That fixes the gap, not Blender's defaults. On one 42 by 42 sheet alone, self collision at 15 mm holds the sheet back: it falls 15 mm by frame 4, against 79 mm with self collision off or at 5 mm. The sheet's 24 mm edges sit inside the 30 mm range. So no layer gap makes the default self distance work on cloth this fine.

The first run's collider stand-ins were also too coarse. They were voxel-remeshed at a 60th of the object's size and not pushed out, so Suzanne's brows and ears stuck out of the stand-in by up to 13.7 mm, and the cloth that rested on the stand-in cut into them. That inflated NeDO's count: 620 cloth-Suzanne pairs then, 51 now. The gap changed between the runs too, so not all of that drop comes from the stand-ins. On the add-on's own single-sheet test, the stand-in change alone took the count from 236 to 30 (commit `9bf9422`).

The old numbers are in `out/compare_blender_cloth_gap12mm/` (the first run, add-on `d6a85ca`) and `out/compare_blender_cloth_gap20mm/` (the 20 mm rerun, same code as this run). `out/` is gitignored.

## Machine and versions

- Apple M3 Pro, 12 CPU cores, 18 GPU cores, 36 GB, macOS 26.5.2.
- Blender 5.3.0 (hash 02f0899d78e3).
- NeDO: NeDO-Metal at `6322482`, MLX 0.32.5, Warp 1.18.0 (CPU collision detection).
- Newton VBD: Newton 1.8.0, Warp 1.17.0, warp-metal 1.17.0.3, with `patches/newton-1.8.0-metal-nextafter.patch`.
- The add-on was at `5d1b5f6`. Its stand-ins are voxel-remeshed at a 120th of the object's size and pushed out by half a voxel (`9bf9422`). Flat meshes such as the floor are closed by Solidify alone, with the top where it was (`5d1b5f6`). Suzanne's stand-in has 61,416 triangles, against 15,228 in the first run.
- Before the runs the load average was 4.6 from desktop apps (window server, terminals, an idle Blender window). They kept running. Bakes ran one at a time, and no other Blender or GPU job ran.

## Contenders

| Name | Solver | Settings |
| --- | --- | --- |
| `blender_q5` | Blender Cloth | Every default: quality 5, 0.3 kg per vertex, tension and compression 15, shear 5, bending 0.5, collision distance 15 mm, collision quality 2. Self Collision (default 15 mm) only in scene B. Colliders have Blender's Collision modifier (outer thickness 20 mm). |
| `blender_q5_self5mm` | Blender Cloth | `blender_q5`, with Self Collision on in every scene at a 5 mm distance. |
| `blender_q10` | Blender Cloth | Quality 10, collision quality 5, Self Collision on in every scene at a 5 mm distance. |
| `nedo_metal` | Add-on, solver NeDO, device Metal (NeDO-Metal) | 20 iterations, 300 Hz steps, self contact always on. |
| `newton_vbd` | Add-on, Newton VBD | Device Metal, 5 substeps, 20 iterations, self contact on. |

The kickoff asked for two Blender runs, defaults and quality 10. Two Blender settings differ from that request:

- Self Collision at the default 15 mm distance exploded in every scene. A first full run used quality 10, collision quality 5, and the default distance. The cloth flew 4 to 34 m from the scene center in scenes A, B, and C, and the scene C bake took 3,433 s. On scene A at quality 5, Impulse Clamping set to 2 did not change the result, and a 5 mm distance fixed it. So both runs with Self Collision everywhere use 5 mm, which is close to NeDO's 2 mm cloth contact distance and VBD's 4 mm.
- `blender_q5_self5mm` was added after that finding. It is the fix a Blender user would most likely try first: keep the default quality and lower the self distance.

## Scenes

The scenes are built from nothing by `scene.py`, the same way for every contender.

- A: one 1 m grid with 50 by 50 vertices (2,500), 0.75 m up, dropped onto a UV sphere (radius 0.3 m) on a 3 m floor plane. 120 frames at 60 fps.
- B: three 1 m grids with 42 by 42 vertices (1,764 each, 24 mm edges), rotated 0, 25, and 50 degrees, 40 mm apart. They drop onto Suzanne (size 0.6, one Subdivision level) on the floor plane. Suzanne turns 75 degrees between frames 91 and 181. 180 frames at 60 fps.
- C: scene A with 100 by 100 vertices (10,000).

NeDO and VBD collide with the closed stand-ins that the add-on's Make Collider builds for the open floor plane and for Suzanne. The sphere is closed, so it collides directly. Blender Cloth collides with the original meshes. In scene B, Blender gets the three sheets as one object, so Self Collision also covers sheet against sheet. NeDO and VBD get three Cloth objects.

## Method

- Bake time is the wall time of the bake call. For Blender, it is `bpy.ops.ptcache.bake` on the cloth's point cache. For the add-on, it is `bpy.ops.newton.bake(wait=True)`. That call also exports the collider frames, starts the worker process, imports the solver, builds the model, and loads the result back.
- `ms/frame` is the mean of the two timed bakes divided by the frame count. `Steady ms/frame` comes from the worker's progress file, from its first frame to its last, so it leaves out start-up. For Blender, which has no start-up, it equals `ms/frame`. `CPU cores busy` is CPU time over wall time, for the Blender process or for the add-on's worker process.
- The first run of every contender ("cold") uses an empty Warp kernel cache. The add-on solvers are then timed on two more runs, which go in opposite contender orders. Blender compiles nothing, so its cold run is the first of its two timed runs.
- macOS keeps its own cache of compiled Metal shaders, and this bench does not clear it, so cold times vary between sessions. The cold VBD bake of scene A took 33.0 s in the 20 mm rerun and 18.5 s in this run. Its warm bakes took 15.8 to 16.7 s in both.
- `audit.py` counts penetrations on every 10th frame and the last, with libigl's CGAL calls. Every contender is scored against the colliders as the user sees them: the sphere or the subdivided Suzanne, and the floor as a closed box whose top is the plane. Both timed runs are audited.
- Stretch is the last-frame length over the rest length of every triangle edge.
- `Farthest vertex` is the largest horizontal distance from the scene center of any cloth vertex at the last frame. A sheet that stays on the collider ends under 0.71 m. A larger value means the cloth flew or slid off.
- `End clearance to body` is the smallest signed distance from a cloth vertex to the sphere or Suzanne at the last frame. A negative value is inside.

## Results

In the penetration tables each cell is the most found in one audited frame, followed by the number of frames that had any. Where the two timed runs differ, the table shows both values.

### Scene A: one sheet, 2,500 vertices, onto a sphere

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 5.3 | 5.3, 5.3 | 44 | 44 to 44 | - | 6.9 |
| blender_q5_self5mm | 6.1 | 6.1, 6.0 | 51 | 50 to 51 | - | 6.9 |
| blender_q10 | 13.5 | 13.5, 13.7 | 113 | 113 to 114 | - | 8.1 |
| nedo_metal | 12.4 | 11.2, 11.0 | 92 | 89 to 90 | 0.4 to 0.4 | 0.4 |
| newton_vbd | 18.5 | 15.8, 15.9 | 132 | 113 to 113 | 1.8 to 1.8 | 0.5 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 1593 (11) | 0 (0) | 0 (0) | 0 (0) | 1.042 | 1.178, 1.190 | 0.39, 0.38 | 31 |
| blender_q5_self5mm | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.042 | 1.194, 1.198 | 0.41, 0.40 | 30 |
| blender_q10 | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.022 | 1.056, 1.055 | 0.41 | 32 |
| nedo_metal | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.051, 1.050 | 1.063 | 0.40, 0.39 | 5 |
| newton_vbd | 20 (10), 18 (10) | 0 (0) | 0 (0) | 0 (0) | 1.020, 1.022 | 1.058, 1.042 | 0.44, 0.41 | 4 |

Render, frames 60 and 120: `out/compare_blender_cloth/side_by_side_A.png`.

### Scene B: three layers onto Suzanne, who turns

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 92.2 | 92.2, 95.1 | 520 | 512 to 528 | - | 3.9 |
| blender_q5_self5mm | 36.5 | 36.5, 37.8 | 207 | 203 to 210 | - | 5.2 |
| blender_q10 | 59.2 | 59.2, 62.7 | 338 | 329 to 348 | - | 6.1 |
| nedo_metal | 27.9 | 28.1, 28.4 | 157 | 151 to 153 | 0.9 to 1.0 | 0.4 |
| newton_vbd | 114.4 | 117.0, 114.2 | 642 | 588 to 605 | 7.9 to 8.1 | 0.2 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 6 (11) | 0 (0) | 247 (7) | 17 (7) | 1.520 | 2.640 | 2.94 | -12 |
| blender_q5_self5mm | 1615 (17) | 414 (17) | 822 (17) | 107 (17) | 1.741 | 4.635 | 1.13 | -11 |
| blender_q10 | 2 (2) | 0 (0) | 0 (0) | 0 (0) | 1.040 | 1.291 | 0.92 | 34 |
| nedo_metal | 0 (0) | 0 (0) | 51 (17) | 0 (0) | 1.049 | 1.104 | 0.52 | 6 |
| newton_vbd | 22 (16), 26 (16) | 0 (0) | 0 (0) | 0 (0) | 1.023 | 1.093, 1.101 | 0.53, 0.55 | 6 |

- `blender_q5` keeps the layers 40 mm apart in free fall. By frame 30 they pile up 65 to 150 mm apart over Suzanne. By frame 90 the red and yellow sheets hang crumpled off one side of her, and during the turn they slide away and fall through the floor plane (to 0.74 m below it). At the end, cloth is 12 mm inside her.
- `blender_q5_self5mm` cuts into Suzanne from frame 20, before the head turn, and the layers pass through each other.
- `blender_q10` has no intersections through frame 160. From frame 150, during the turn, the top two sheets (blue, then yellow) slide off Suzanne onto the floor, which is why its farthest vertex is 0.92 m. Only the red sheet stays on her.
- `nedo_metal` holds all three layers on Suzanne to the end. Its cloth-Suzanne pairs peak at 51 at frame 20, when the sheets land, and stay at 23 to 38 after. No cloth vertex is inside her. The NeDO-Metal README traces such pairs to Suzanne's features cutting between cloth vertices, because NeDO's body contact acts on cloth vertices only.

Render, frames 90 and 180: `out/compare_blender_cloth/side_by_side_B.png`.

### Scene C: one sheet, 10,000 vertices, onto a sphere

| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |
| --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 24.7 | 24.7, 25.1 | 208 | 206 to 209 | - | 5.3 |
| blender_q5_self5mm | 48.2 | 48.2, 45.9 | 392 | 382 to 402 | - | 4.5 |
| blender_q10 | 167.4 | 167.4, 150.5 | 1324 | 1254 to 1395 | - | 4.9 |
| nedo_metal | 22.4 | 21.2, 20.8 | 175 | 169 to 173 | 0.5 to 0.6 | 0.3 |
| newton_vbd | 29.9 | 26.8, 26.4 | 222 | 192 to 195 | 2.9 to 2.9 | 0.3 |

| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blender_q5 | 3655 (12) | 0 (0) | 0 (0) | 0 (0) | 1.038 | 1.183 | 0.36 | 29 |
| blender_q5_self5mm | 19 (3) | 0 (0) | 0 (0) | 0 (0) | 1.101 | 1.276 | 0.36 | 28 |
| blender_q10 | 1 (2) | 0 (0) | 0 (0) | 0 (0) | 1.180 | 1.297 | 0.49 | 31 |
| nedo_metal | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1.048, 1.047 | 1.063 | 0.38 | 5 |
| newton_vbd | 45 (10), 48 (10) | 0 (0) | 0 (0) | 0 (0) | 1.046 | 1.070 | 0.37, 0.38 | 4 |

`blender_q5_self5mm` and `blender_q10` leave a rippled surface on this mesh, which shows in their stretch. `blender_q10` also slides off the sphere.

Render, frames 60 and 120: `out/compare_blender_cloth/side_by_side_C.png`.

## How much the times move

Scenes A and C are the same code in this run and in the 20 mm rerun, so each contender has four timed bakes there, from two sessions. NeDO took 11.0 to 14.0 s on A and 20.8 to 21.2 s on C. Blender quality 10 took 13.5 to 13.9 s on A and 149.9 to 167.4 s on C. Blender quality 5 took 5.2 to 5.3 s on A and 23.2 to 25.1 s on C. Every ranking in the verdict holds across all four.

## What is and isn't comparable

- The materials differ. NeDO uses a material learned from garment data, and it has no stiffness or mass setting. VBD uses the add-on's fixed parameters (0.2 kg/m², `tri_ke` 1000). Blender uses springs with a mass per vertex, so its 2,500-vertex sheet weighs 750 kg and its 10,000-vertex sheet weighs 3,000 kg, with the same spring stiffness. The sheets are not the same cloth. Stretch shows how far each model lets edges grow, not accuracy against one real fabric.
- Blender's cloth falls faster than gravity at 60 fps. With self collision off, a scene B sheet falls 79 mm by frame 4 and 226 mm by frame 8, where free fall gives 22 mm and 87 mm. NeDO's sheets fall at free-fall speed. So Blender's sheets reach Suzanne sooner. The cause was not checked.
- The hardware differs. Blender Cloth runs on CPU threads, with 4 to 8 of the 12 cores busy. NeDO and VBD run on the 18-core GPU, and their workers keep 0.2 to 0.5 CPU cores busy. NeDO-Metal also runs collision detection on 4 CPU threads with Warp. A faster CPU helps Blender, and a larger GPU helps the add-on.
- The contact gap differs. Blender stops cloth about 30 mm from the sphere (15 mm collision distance plus the collider's 20 mm outer thickness), and the gap is visible. So Blender's zero collider pairs come with a gap that NeDO (5 to 6 mm) and VBD (4 to 6 mm) do not leave.
- The colliders differ. NeDO and VBD collide with voxel stand-ins, and Blender with the original meshes. All contenders are scored against the original meshes.
- The step rate is 300 Hz everywhere except Blender quality 10 (600 Hz). Blender quality 5 at 60 fps takes 5 steps per frame, NeDO always steps at 300 Hz, and VBD runs 5 substeps per frame.
- The add-on's time includes 0.4 to 8.1 s of start-up per bake (worker process, imports, model build, collider export) that Blender does not pay. `Steady ms/frame` leaves it out.
- Repeatability differs. At the last frame, the two timed runs differ by up to 10 cm for VBD and up to 10 cm for NeDO (scene C; NeDO's scene B runs match exactly). Blender's runs differ by 2 to 4 cm in scene A and not at all in B and C. Blender's and NeDO's penetration counts match across runs, and VBD's do not.

## What limits each number

- Blender Cloth is CPU-bound, with 4 to 8 cores busy. Self Collision is the largest cost: scene C takes 25 s without it and 46 to 48 s with it at quality 5. In scene B the default 15 mm self distance costs most: 92 to 95 s, against 37 to 38 s at 5 mm.
- NeDO's steady time goes from 89 to 90 ms/frame at 2,500 vertices to 169 to 173 ms/frame at 10,000. That is 1.9 times the time for 4 times the vertices. Inferred, not profiled: a fixed cost per iteration dominates, since each frame runs 5 steps of 20 network iterations.
- VBD's steady time goes from 113 to 192 to 195 ms/frame for the same change, 1.7 times. In scene B it rose from 196 to 197 ms/frame in the first run to 588 to 605 now, while Suzanne's stand-in grew from 15,228 to 61,416 triangles. NeDO's scene B time barely moved (147 to 148 then, 151 to 153 now). Inferred, not profiled: VBD's cost grows with collider triangles, plus the backend's copy of collider positions through NumPy on every substep.
- After this run, Newton VBD stopped using the stand-ins, which only NeDO needs, and collides with the visible mesh instead. On the Suzanne demo (three layers, 60 frames) that took VBD from 1,191 to 135 ms/frame on the M3 Pro and from 2,217 to 135 ms/frame on the RTX A4000. The VBD rows above predate that change.

## Rerun

You need the environments from `scripts/setup_mac.sh`, the add-on linked as the extension `bl_ext.user_default.newton_blender`, the NeDO-Metal environment `.envs/nedo-metal` with libigl added: `(cd .envs/nedo-metal && uv sync --locked --python 3.12 --extra garments --extra intersections)`. Running `scripts/setup_mac.sh` again removes libigl, and `ffmpeg`. Set `BLENDER` if Blender is not at `/Applications/Blender-5.3.app`.

From the repository root, run:

```sh
.envs/nedo-metal/.venv/bin/python bench/compare_blender_cloth/run.py
```

The run takes about 27 minutes. It writes `results.json` here and the runs, logs, renders, and `tables.md` to `out/compare_blender_cloth/`. Use `--scenes` and `--contenders` to run a subset, `--resume` to keep finished bakes, and `--skip-bake` to audit and render the bakes already there.

- `scene.py` builds the scenes and bakes, writes the reference colliders, and renders, inside Blender.
- `audit.py` scores one bake.
- `run.py` runs everything in order and writes the tables.
