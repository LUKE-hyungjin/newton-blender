# SPDX-License-Identifier: GPL-3.0-or-later
"""Benchmark scenes for comparing Blender Cloth with the add-on's solvers. Runs inside Blender; run.py drives it.

    Blender -b --factory-startup --python scene.py -- bake <scene> <contender> <run_dir>
    Blender -b --factory-startup --python scene.py -- refs <scene> <out.npz>
    Blender -b --factory-startup --python scene.py -- render <scene> <out_dir> <frame,frame> <label>=<run_dir> ...

A bake writes <run_dir>/run.json (timing, settings) and a job folder in the worker's layout: cloth_<i>.npz with
the rest mesh and result_<i>.npy with positions [frames+1, verts, 3] in world space, one per sheet.
"""

import json
import math
import pathlib
import resource
import sys
import threading
import time

import addon_utils
import bpy
import numpy as np

# Sheets are (vertices per side, rotation about Z in degrees). Layers stack 40 mm apart. Blender's self
# collision pushes apart layers closer than twice its distance (30 mm at the default 15 mm), even in free fall.
SCENES = {
    "A": {"frames": 120, "collider": "sphere", "sheets": [(50, 0)], "sheet_z": 0.75},
    "B": {"frames": 180, "collider": "suzanne", "sheets": [(42, 0), (42, 25), (42, 50)], "sheet_z": 0.72},
    "C": {"frames": 120, "collider": "sphere", "sheets": [(100, 0)], "sheet_z": 0.75},
}
LAYER_GAP = 0.040
FPS = 60

# Blender Cloth keeps every default except these. "layers": self collision only where a scene has several sheets.
# With self collision on at the default 15 mm distance, a first run at quality 10 exploded in every scene, so the runs
# with self collision everywhere use 5 mm, which is below the 40 mm layer gap and the 10 to 24 mm edges.
CONTENDERS = {
    "blender_q5": {"kind": "blender", "quality": 5, "collision_quality": 2, "self_collision": "layers"},
    "blender_q5_self5mm": {"kind": "blender", "quality": 5, "collision_quality": 2, "self_collision": "always", "self_distance_min": 0.005},
    "blender_q10": {"kind": "blender", "quality": 10, "collision_quality": 5, "self_collision": "always", "self_distance_min": 0.005},
    "nedo_metal": {"kind": "addon", "solver": "nedo", "device": "metal"},
    "newton_vbd": {"kind": "addon", "solver": "newton_vbd", "device": "metal"},
}
COLORS = [(0.85, 0.25, 0.2, 1), (0.95, 0.75, 0.3, 1), (0.2, 0.45, 0.85, 1)]


def build(name):
    """Make the scene from nothing: floor plane, collider, sheets, camera. Returns (sheets, colliders)."""
    spec = SCENES[name]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.render.fps = 1, 1 + spec["frames"], FPS

    bpy.ops.mesh.primitive_plane_add(size=3.0, location=(0, 0, 0))
    floor = bpy.context.active_object
    floor.name = "Floor"
    floor.color = (0.35, 0.35, 0.37, 1)

    if spec["collider"] == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(0, 0, 0.3))
        body = bpy.context.active_object
        body.name = "Sphere"
    else:
        bpy.ops.mesh.primitive_monkey_add(size=0.6, location=(0, 0, 0.32))
        body = bpy.context.active_object
        body.name = "Suzanne"
        body.modifiers.new("Subdivision", "SUBSURF").levels = 1
        # Turn the head 75 degrees over the second half.
        body.keyframe_insert("rotation_euler", frame=1 + spec["frames"] // 2)
        body.rotation_euler = (0, 0, math.radians(75))
        body.keyframe_insert("rotation_euler", frame=1 + spec["frames"])
        body.rotation_euler = (0, 0, 0)
    bpy.ops.object.shade_smooth()
    body.color = (0.75, 0.72, 0.68, 1)

    sheets = []
    for k, (n, degrees) in enumerate(spec["sheets"]):
        z = spec["sheet_z"] + LAYER_GAP * k
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=n - 1, y_subdivisions=n - 1, size=1.0, location=(0, 0, z), rotation=(0, 0, math.radians(degrees)))
        sheet = bpy.context.active_object
        sheet.name = f"Cloth{k}"
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        bpy.ops.object.shade_smooth()
        sheet.color = COLORS[k]
        sheets.append(sheet)

    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(cam)
    cam.location, cam.data.lens = (2.1, -2.3, 1.45), 55
    target = bpy.data.objects.new("CameraTarget", None)
    target.location = (0, 0, 0.3)
    scene.collection.objects.link(target)
    cam.constraints.new("TRACK_TO").target = target
    scene.camera = cam
    return sheets, [body, floor]


def rest_mesh(obj):
    """World-space vertices and loop triangles of an object's base mesh, the same arrays the add-on exports."""
    mesh = obj.data
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    m = np.array(obj.matrix_world, np.float32)
    mesh.calc_loop_triangles()
    tris = np.empty(len(mesh.loop_triangles) * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", tris)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], tris.reshape(-1, 3)


def evaluated_verts(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    source = obj.evaluated_get(depsgraph)
    mesh = source.to_mesh()
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    m = np.array(source.matrix_world, np.float32)
    source.to_mesh_clear()
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def evaluated_tris(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    source = obj.evaluated_get(depsgraph)
    mesh = source.to_mesh()
    mesh.calc_loop_triangles()
    tris = np.empty(len(mesh.loop_triangles) * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", tris)
    source.to_mesh_clear()
    return tris.reshape(-1, 3)


def bake_blender(scene_name, contender, run_dir):
    spec, settings = SCENES[scene_name], CONTENDERS[contender]
    sheets, colliders = build(scene_name)
    scene = bpy.context.scene
    rest = [rest_mesh(s) for s in sheets]

    # Several sheets become one object, so Self Collision also covers sheet against sheet.
    if len(sheets) > 1:
        verts, faces, offset = [], [], 0
        for s, (v, _) in zip(sheets, rest):
            verts.append(v)
            faces += [[i + offset for i in p.vertices] for p in s.data.polygons]
            offset += len(v)
        mesh = bpy.data.meshes.new("ClothLayers")
        mesh.from_pydata(np.concatenate(verts).tolist(), [], faces)
        for s in sheets:
            bpy.data.objects.remove(s)
        cloth = bpy.data.objects.new("ClothLayers", mesh)
        scene.collection.objects.link(cloth)
    else:
        cloth = sheets[0]

    mod = cloth.modifiers.new("Cloth", "CLOTH")
    mod.settings.quality = settings["quality"]
    mod.collision_settings.collision_quality = settings["collision_quality"]
    mod.collision_settings.use_self_collision = settings["self_collision"] == "always" or len(sheets) > 1
    if "self_distance_min" in settings:
        mod.collision_settings.self_distance_min = settings["self_distance_min"]
    mod.point_cache.frame_start, mod.point_cache.frame_end = scene.frame_start, scene.frame_end
    for c in colliders:
        c.modifiers.new("Collision", "COLLISION")
    bpy.ops.wm.save_as_mainfile(filepath=str(run_dir / "scene.blend"))

    cpu0, t0 = time.process_time(), time.perf_counter()
    with bpy.context.temp_override(scene=scene, active_object=cloth, point_cache=mod.point_cache):
        result = bpy.ops.ptcache.bake(bake=True)
    wall, cpu = time.perf_counter() - t0, time.process_time() - cpu0
    cache_info = mod.point_cache.info

    t1 = time.perf_counter()
    frames = []
    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        frames.append(evaluated_verts(cloth))
    positions = np.stack(frames)
    readback = time.perf_counter() - t1
    job_dir = run_dir / "job"
    job_dir.mkdir()
    start = 0
    for i, (v, tris) in enumerate(rest):
        np.savez(job_dir / f"cloth_{i}.npz", verts=v, tris=tris)
        np.save(job_dir / f"result_{i}.npy", positions[:, start : start + len(v)].astype(np.float32))
        start += len(v)

    s, c = mod.settings, mod.collision_settings
    return {
        "ok": result == {"FINISHED"} and bool(np.isfinite(positions).all()),
        "wall_s": wall,
        "cpu_s": cpu,
        "readback_s": readback,
        "cache_info": cache_info,
        "job_dir": "job",
        "settings": {
            "quality": s.quality,
            "mass_per_vertex_kg": round(s.mass, 4),
            "tension": s.tension_stiffness,
            "compression": s.compression_stiffness,
            "shear": s.shear_stiffness,
            "bending": s.bending_stiffness,
            "air_damping": s.air_damping,
            "collision_quality": c.collision_quality,
            "distance_min_m": round(c.distance_min, 4),
            "self_collision": c.use_self_collision,
            "self_distance_min_m": round(c.self_distance_min, 4),
            "collider_thickness_outer_m": round(colliders[0].collision.thickness_outer, 4),
            "threads": scene.render.threads,
        },
    }


class ProgressPoller(threading.Thread):
    """Records (time, frame) whenever the worker's progress.json reports a new frame."""

    def __init__(self, cache):
        super().__init__(daemon=True)
        self.cache, self.marks, self.done = cache, [], threading.Event()

    def run(self):
        last = -1
        while not self.done.is_set():
            for path in self.cache.glob("job_*/progress.json"):
                try:
                    frame = json.loads(path.read_text())["frame"]
                except (OSError, ValueError, KeyError):
                    continue
                if frame != last:
                    self.marks.append((time.perf_counter(), frame))
                    last = frame
            time.sleep(0.05)


def bake_addon(scene_name, contender, run_dir):
    settings = CONTENDERS[contender]
    sheets, colliders = build(scene_name)
    # After build(): reading factory settings would disable the add-on again.
    addon_utils.enable("bl_ext.user_default.newton_blender", default_set=True)
    scene = bpy.context.scene
    for s in sheets:
        s.newton_role = "CLOTH"
    with bpy.context.temp_override(selected_objects=colliders, active_object=colliders[0]):
        bpy.ops.newton.make_collider()
    newton = scene.newton
    newton.solver, newton.device = settings["solver"], settings["device"]
    cache = run_dir / "cache"
    newton.cache_dir = str(cache) + "/"
    bpy.ops.wm.save_as_mainfile(filepath=str(run_dir / "scene.blend"))
    stand_ins = {}
    for o in scene.objects:
        if o.name.endswith("_collider"):
            z = evaluated_verts(o)[:, 2]
            stand_ins[o.name] = [round(float(z.min()), 4), round(float(z.max()), 4)]

    poller = ProgressPoller(cache)
    poller.start()
    children0, t0 = resource.getrusage(resource.RUSAGE_CHILDREN), time.perf_counter()
    result = bpy.ops.newton.bake(wait=True)
    wall = time.perf_counter() - t0
    children1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    poller.done.set()
    poller.join()

    job_dir = next(cache.glob("job_*"))
    progress = json.loads((job_dir / "progress.json").read_text())
    marks = [(t - t0, f) for t, f in poller.marks if f >= 1]
    (t_first, f_first), (t_last, f_last) = marks[0], marks[-1]
    return {
        "ok": result == {"FINISHED"} and progress["status"] == "done",
        "wall_s": wall,
        "worker_cpu_s": (children1.ru_utime + children1.ru_stime) - (children0.ru_utime + children0.ru_stime),
        "worker_ms_per_frame": progress["ms_per_frame"],
        "first_frame_s": t_first,
        "steady_ms_per_frame": (t_last - t_first) / max(f_last - f_first, 1) * 1e3,
        "job_dir": str(job_dir.relative_to(run_dir)),
        "settings": {
            "solver": newton.solver,
            "device": newton.device,
            "substeps": newton.substeps,
            "iterations": newton.iterations,
            "self_contact": newton.self_contact,
            "stand_in_z_range_m": stand_ins,
        },
    }


def bake(scene_name, contender, run_dir):
    run_dir.mkdir(parents=True, exist_ok=True)
    kind = CONTENDERS[contender]["kind"]
    info = (bake_blender if kind == "blender" else bake_addon)(scene_name, contender, run_dir)
    info.update(scene=scene_name, contender=contender, kind=kind, frames=SCENES[scene_name]["frames"], blender=bpy.app.version_string)
    (run_dir / "run.json").write_text(json.dumps(info, indent=2))
    print("RESULT", json.dumps({k: info[k] for k in ("ok", "wall_s")}))


def refs(scene_name, out):
    """The colliders as the user sees them, per frame. The open floor plane becomes a closed box with the same top."""
    _, (body, floor) = build(scene_name)
    scene = bpy.context.scene
    frames = []
    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        frames.append(evaluated_verts(body))
    plane = evaluated_verts(floor)
    (x0, y0, z), (x1, y1, _) = plane.min(0), plane.max(0)
    box = np.array([[x, y, zz] for zz in (z - 0.5, z) for y in (y0, y1) for x in (x0, x1)], np.float32)
    box_tris = np.array([[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4], [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]], np.int32)
    np.savez(
        out,
        names=np.array([body.name, floor.name]),
        verts_0=np.stack(frames),
        tris_0=evaluated_tris(body),
        verts_1=np.repeat(box[None], len(frames), axis=0),
        tris_1=box_tris,
    )
    print("RESULT wrote", out)


def render(scene_name, out_dir, frames, runs):
    sheets, _ = build(scene_name)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light, scene.display.shading.color_type = "STUDIO", "OBJECT"
    scene.display.shading.show_shadows = True
    scene.render.resolution_x, scene.render.resolution_y = 960, 540
    scene.render.use_stamp = True
    for field in [p.identifier for p in scene.render.bl_rna.properties if p.identifier.startswith("use_stamp_")]:
        setattr(scene.render, field, False)
    scene.render.use_stamp_note, scene.render.stamp_font_size = True, 28
    scene.render.stamp_foreground, scene.render.stamp_background = (1, 1, 1, 1), (0, 0, 0, 1)
    scene.render.image_settings.color_mode = "RGB"
    out_dir.mkdir(parents=True, exist_ok=True)
    for label, run_dir in runs:
        info = json.loads((run_dir / "run.json").read_text())
        job_dir = run_dir / info["job_dir"]
        results = [np.load(job_dir / f"result_{i}.npy") for i in range(len(sheets))]
        for f in frames:
            scene.frame_set(scene.frame_start + f)
            for sheet, positions in zip(sheets, results):
                sheet.data.vertices.foreach_set("co", positions[f].ravel())
                sheet.data.update()
            scene.render.stamp_note_text = f"{label}   frame {f}"
            scene.render.filepath = str(out_dir / f"{label}_f{f:03d}.png")
            bpy.ops.render.render(write_still=True)
    print("RESULT rendered", out_dir)


def main():
    mode, *args = sys.argv[sys.argv.index("--") + 1 :]
    if mode == "bake":
        bake(args[0], args[1], pathlib.Path(args[2]).resolve())
    elif mode == "refs":
        refs(args[0], pathlib.Path(args[1]).resolve())
    elif mode == "render":
        runs = [(a.split("=", 1)[0], pathlib.Path(a.split("=", 1)[1]).resolve()) for a in args[3:]]
        render(args[0], pathlib.Path(args[1]).resolve(), [int(f) for f in args[2].split(",")], runs)
    else:
        raise SystemExit(f"unknown mode {mode}")


main()
