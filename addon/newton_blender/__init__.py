# SPDX-License-Identifier: GPL-3.0-or-later
"""Newton Blender: bake cloth with Newton or NeDO in an external worker process and play it back with Mesh Cache."""

import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import time

import bpy
import numpy as np

SOLVER_ITEMS = [
    # Blender saves enums by number, so each item keeps a fixed number when the list changes.
    ("nedo_metal", "NeDO (Apple GPU)", "NeDO through NeDO-Metal, an MLX + Metal port. Metal only", "", 1),
    ("nedo_official", "NeDO (NVIDIA GPU)", "The official NeDO code. CUDA on Linux or WSL2 only", "", 0),
    ("newton_vbd", "Newton VBD", "Newton's Vertex Block Descent cloth solver", "", 3),
]
SUPPORTED_DEVICES = {"nedo_metal": ("metal",), "nedo_official": ("cuda",), "newton_vbd": ("cpu", "metal", "cuda")}
DEVICE_ITEMS = [
    ("cpu", "CPU", "Run on the CPU", "", 0),
    ("metal", "Metal (Apple GPU)", "Run on the Apple GPU", "", 1),
    ("cuda", "CUDA (NVIDIA GPU)", "Run on an NVIDIA GPU", "", 2),
]


def prefs():
    return bpy.context.preferences.addons[__package__].preferences


class NewtonBlenderPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    repo_root: bpy.props.StringProperty(name="newton-blender checkout", subtype="DIR_PATH", description="Folder that holds worker/run.py")
    nedo_root: bpy.props.StringProperty(name="NeDO checkout", subtype="DIR_PATH", description="Official NeDO repository (for the NeDO official solver)")
    python_newton_vbd: bpy.props.StringProperty(name="Python for Newton VBD", subtype="FILE_PATH", description="Environment with newton and warp (plus warp-metal for Metal)")
    python_nedo_official: bpy.props.StringProperty(name="Python for NeDO (official)", subtype="FILE_PATH", description="Environment with torch and the official NeDO code (Linux + CUDA for self-contact)")
    python_nedo_metal: bpy.props.StringProperty(name="Python for NeDO-Metal", subtype="FILE_PATH", description="NeDO-Metal's uv environment")

    def draw(self, context):
        for name in ("repo_root", "nedo_root", "python_newton_vbd", "python_nedo_official", "python_nedo_metal"):
            self.layout.prop(self, name)


class NewtonSceneSettings(bpy.types.PropertyGroup):
    solver: bpy.props.EnumProperty(name="Solver", items=SOLVER_ITEMS, default="nedo_metal")
    device: bpy.props.EnumProperty(name="Device", items=DEVICE_ITEMS, default="metal")
    substeps: bpy.props.IntProperty(name="Substeps", default=5, min=1, description="Solver steps per frame (NeDO uses its own 300 Hz step)")
    iterations: bpy.props.IntProperty(name="Iterations", default=10, min=1)
    self_contact: bpy.props.BoolProperty(name="Self contact", default=True)
    cache_dir: bpy.props.StringProperty(name="Cache folder", subtype="DIR_PATH", default="//newton_cache/")
    status: bpy.props.StringProperty(name="Status", default="")


ROLE_ITEMS = [("NONE", "None", ""), ("CLOTH", "Cloth", "Simulated by the solver"), ("COLLIDER", "Collider", "Animated obstacle")]


def world_verts(obj, depsgraph, evaluated):
    source = obj.evaluated_get(depsgraph) if evaluated else obj
    mesh = source.to_mesh() if evaluated else source.data
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    m = np.array(source.matrix_world, np.float32)
    out = co @ m[:3, :3].T + m[:3, 3]
    if evaluated:
        source.to_mesh_clear()
    return out


def triangles(obj, depsgraph, evaluated):
    source = obj.evaluated_get(depsgraph) if evaluated else obj
    mesh = source.to_mesh() if evaluated else source.data
    mesh.calc_loop_triangles()
    tris = np.empty(len(mesh.loop_triangles) * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", tris)
    if evaluated:
        source.to_mesh_clear()
    return tris.reshape(-1, 3)


def pinned_indices(obj):
    group = obj.vertex_groups.get("Pin")
    if group is None:
        return np.zeros(0, np.int32)
    return np.array([v.index for v in obj.data.vertices if any(g.group == group.index and g.weight > 0.5 for g in v.groups)], np.int32)


def write_pc2(path, frames):
    with open(path, "wb") as f:
        f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, frames.shape[1], 1.0, 1.0, frames.shape[0]))
        f.write(frames.astype("<f4").tobytes())


def import_job_module(repo_root):
    worker = str(pathlib.Path(bpy.path.abspath(repo_root)) / "worker")
    if worker not in sys.path:
        sys.path.insert(0, worker)
    import job

    return job


def export_job(context, live=False):
    """Write the scene as a job directory. Returns (job_module, job_dir, cloth_names), or raises ValueError.
    A live job holds only the first frame of each collider; the live worker receives the rest frame by frame."""
    scene, settings, p = context.scene, context.scene.newton, prefs()
    if not p.repo_root:
        raise ValueError("Set the newton-blender checkout in the add-on preferences")
    if settings.device not in SUPPORTED_DEVICES[settings.solver]:
        raise ValueError(f"{settings.solver} runs on {', '.join(SUPPORTED_DEVICES[settings.solver])}, not {settings.device}")
    job_mod = import_job_module(p.repo_root)
    cloths = [o for o in scene.objects if o.type == "MESH" and o.newton_role == "CLOTH"]
    colliders = [o for o in scene.objects if o.type == "MESH" and o.newton_role == "COLLIDER"]
    if not cloths:
        raise ValueError("Mark at least one mesh as Cloth in the Newton panel")

    frame_start, frame_end = scene.frame_start, scene.frame_start + 1 if live else scene.frame_end
    depsgraph = context.evaluated_depsgraph_get()
    scene.frame_set(frame_start)
    job_cloths = [job_mod.Cloth(world_verts(o, depsgraph, False), triangles(o, depsgraph, False), pinned_indices(o)) for o in cloths]
    collider_tris = [triangles(o, depsgraph, True) for o in colliders]
    collider_frames = [[] for _ in colliders]
    for f in range(frame_start, frame_end + 1):
        scene.frame_set(frame_start if live else f)
        depsgraph = context.evaluated_depsgraph_get()
        for out, o in zip(collider_frames, colliders):
            out.append(world_verts(o, depsgraph, True))
    scene.frame_set(frame_start)
    job_colliders = [job_mod.Collider(np.stack(v), t) for v, t in zip(collider_frames, collider_tris)]

    job_settings = job_mod.JobSettings(
        solver=settings.solver,
        device=settings.device,
        frames=frame_end - frame_start,
        fps=scene.render.fps,
        substeps=settings.substeps,
        iterations=settings.iterations,
        self_contact=settings.self_contact,
    )
    cache = pathlib.Path(bpy.path.abspath(settings.cache_dir)) if bpy.data.filepath else pathlib.Path(tempfile.gettempdir()) / "newton_cache"
    job_dir = cache / f"{'live' if live else 'job'}_{time.strftime('%Y%m%d_%H%M%S')}"
    job_mod.save_job(job_dir, job_mod.Job(job_settings, job_cloths, job_colliders))
    names = [o.name for o in cloths]
    (job_dir / "blender.json").write_text(json.dumps({"cloths": names}))
    return job_mod, job_dir, names


def attach_results(context, job_mod, job_dir, cloth_names):
    scene = context.scene
    for i, name in enumerate(cloth_names):
        obj = scene.objects[name]
        world = job_mod.load_result(job_dir, i)
        inv = np.array(obj.matrix_world.inverted(), np.float32)
        local = world @ inv[:3, :3].T + inv[:3, 3]
        pc2 = job_dir / f"{name}.pc2"
        write_pc2(pc2, local)
        mod = obj.modifiers.get("NewtonCache") or obj.modifiers.new("NewtonCache", "MESH_CACHE")
        mod.cache_format, mod.filepath, mod.frame_start = "PC2", str(pc2), float(scene.frame_start)
        obj.modifiers.move(obj.modifiers.find(mod.name), 0)


class NEWTON_OT_export_job(bpy.types.Operator):
    bl_idname = "newton.export_job"
    bl_label = "Export Job"
    bl_description = "Write the scene as a job folder to run on another machine with worker/run.py"

    def execute(self, context):
        try:
            _, job_dir, _ = export_job(context)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        context.scene.newton.status = f"Exported {job_dir}"
        self.report({"INFO"}, f"Job written to {job_dir}")
        return {"FINISHED"}


class NEWTON_OT_import_result(bpy.types.Operator):
    bl_idname = "newton.import_result"
    bl_label = "Import Result"
    bl_description = "Attach the result of a job that was run elsewhere"

    directory: bpy.props.StringProperty(subtype="DIR_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        job_dir = pathlib.Path(bpy.path.abspath(self.directory))
        job_mod = import_job_module(prefs().repo_root)
        progress = job_mod.read_progress(job_dir) or {}
        if progress.get("status") != "done":
            self.report({"ERROR"}, f"{job_dir} has no finished result (status: {progress.get('status')})")
            return {"CANCELLED"}
        names = json.loads((job_dir / "blender.json").read_text())["cloths"]
        attach_results(context, job_mod, job_dir, names)
        context.scene.newton.status = f"Imported, {progress['ms_per_frame']:.0f} ms/frame"
        return {"FINISHED"}


class NEWTON_OT_bake(bpy.types.Operator):
    bl_idname = "newton.bake"
    bl_label = "Bake"
    bl_description = "Export the scene, run the solver in a worker process and attach the result as Mesh Cache"

    wait: bpy.props.BoolProperty(name="Wait", default=False, description="Block until the worker finishes (for scripts and background mode)")

    _timer = None
    _process = None

    def execute(self, context):
        settings, p = context.scene.newton, prefs()
        try:
            job_mod, job_dir, cloth_names = export_job(context)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        python = getattr(p, f"python_{settings.solver}")
        if not python:
            self.report({"ERROR"}, f"Set the Python for {settings.solver} in the add-on preferences")
            return {"CANCELLED"}
        env = dict(os.environ)
        if p.nedo_root:
            env["NEDO_ROOT"] = bpy.path.abspath(p.nedo_root)
        run_py = pathlib.Path(bpy.path.abspath(p.repo_root)) / "worker" / "run.py"
        log = open(job_dir / "worker.log", "w")
        NEWTON_OT_bake._process = subprocess.Popen([bpy.path.abspath(python), str(run_py), str(job_dir)], env=env, stdout=log, stderr=subprocess.STDOUT)
        self.job_dir, self.cloth_names, self.job_mod = job_dir, cloth_names, job_mod
        settings.status = f"Running {settings.solver} on {settings.device}..."
        if self.wait:
            NEWTON_OT_bake._process.wait()
            progress = job_mod.read_progress(job_dir) or {}
            if progress.get("status") != "done":
                print(progress.get("error") or (job_dir / "worker.log").read_text()[-2000:])
                self.report({"ERROR"}, "Worker failed")
                return {"CANCELLED"}
            attach_results(context, job_mod, job_dir, cloth_names)
            settings.status = f"Done, {progress['ms_per_frame']:.0f} ms/frame"
            return {"FINISHED"}
        self._timer = context.window_manager.event_timer_add(0.5, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            NEWTON_OT_bake._process.terminate()
            return self.finish(context, "Cancelled")
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        progress = self.job_mod.read_progress(self.job_dir) or {}
        settings = context.scene.newton
        if progress.get("status") == "running":
            settings.status = f"Frame {progress['frame']}/{progress['frames']}, {progress['ms_per_frame']:.0f} ms/frame"
        if NEWTON_OT_bake._process.poll() is None:
            for area in context.screen.areas:
                area.tag_redraw()
            return {"PASS_THROUGH"}
        if progress.get("status") != "done":
            error = progress.get("error") or (self.job_dir / "worker.log").read_text()[-2000:]
            print(error)
            self.report({"ERROR"}, "Worker failed; see the system console or worker.log")
            return self.finish(context, "Failed: " + error.strip().splitlines()[-1] if error.strip() else "Failed")
        attach_results(context, self.job_mod, self.job_dir, self.cloth_names)
        return self.finish(context, f"Done, {progress['ms_per_frame']:.0f} ms/frame")

    def finish(self, context, status):
        context.window_manager.event_timer_remove(self._timer)
        context.scene.newton.status = status
        for area in context.screen.areas:
            area.tag_redraw()
        return {"FINISHED"}



LIVE_SOLVERS = ("nedo_metal",)


class LiveSession:
    """A running live worker. Each forward frame step sends the colliders and puts the returned cloth on the meshes."""

    def __init__(self, context, job_mod, job_dir, cloth_names):
        scene, p = context.scene, prefs()
        self.scene = scene
        self.cloths = [scene.objects[n] for n in cloth_names]
        self.colliders = [o for o in scene.objects if o.type == "MESH" and o.newton_role == "COLLIDER"]
        self.sizes = [len(o.data.vertices) for o in self.cloths]
        self.rest = []
        for o in self.cloths:
            co = np.empty(len(o.data.vertices) * 3, np.float32)
            o.data.vertices.foreach_get("co", co)
            self.rest.append(co)
            cache = o.modifiers.get("NewtonCache")
            if cache:
                cache.show_viewport = False
        self.job_dir = job_dir
        self.frames = {}
        self.last_frame = None
        self.ms = 0.0
        self.error = ""
        self.sync_mode = scene.sync_mode
        scene.sync_mode = "NONE"
        python = bpy.path.abspath(getattr(p, f"python_{context.scene.newton.solver}"))
        live_py = pathlib.Path(bpy.path.abspath(p.repo_root)) / "worker" / "live.py"
        self.log = open(job_dir / "live.log", "w")
        self.process = subprocess.Popen([python, str(live_py), str(job_dir)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)
        self.apply(self.receive(), scene.frame_current)

    def receive(self):
        kind = self.process.stdout.read(1)
        if kind == b"E":
            (n,) = struct.unpack("<I", self.process.stdout.read(4))
            raise RuntimeError(self.process.stdout.read(n).decode())
        if kind != b"O":
            raise RuntimeError("the live worker stopped; see live.log in " + str(self.job_dir))
        n = sum(self.sizes)
        return np.frombuffer(self.process.stdout.read(n * 12), "<f4").reshape(n, 3)

    def send(self, command, depsgraph):
        bodies = np.concatenate([world_verts(o, depsgraph, True) for o in self.colliders]).astype("<f4")
        self.process.stdin.write(command + bodies.tobytes())
        self.process.stdin.flush()
        return self.receive()

    def apply(self, world, frame):
        start = 0
        for o, n in zip(self.cloths, self.sizes):
            inv = np.array(o.matrix_world.inverted(), np.float32)
            local = world[start : start + n] @ inv[:3, :3].T + inv[:3, 3]
            o.data.vertices.foreach_set("co", local.astype(np.float32).ravel())
            o.data.update()
            start += n
        self.frames[frame] = world.copy()
        self.last_frame = frame

    def on_frame(self, scene, depsgraph):
        frame = scene.frame_current
        if frame == self.last_frame or self.error:
            return
        try:
            started = time.perf_counter()
            if frame == scene.frame_start or self.last_frame is None or frame < self.last_frame:
                self.frames.clear()
                world = self.send(b"R", depsgraph)
            else:
                world = self.send(b"S", depsgraph)
            self.ms = (time.perf_counter() - started) * 1e3
            self.apply(world, frame)
        except Exception as error:
            self.error = str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__
            print(error)

    def recorded(self):
        """Frames recorded contiguously from the scene start, or None."""
        start = self.scene.frame_start
        n = 0
        while start + n in self.frames:
            n += 1
        return np.stack([self.frames[start + i] for i in range(n)]) if n > 1 else None

    def stop(self, context, keep):
        try:
            self.process.stdin.write(b"Q")
            self.process.stdin.flush()
            self.process.wait(timeout=5)
        except Exception:
            self.process.kill()
        self.log.close()
        self.scene.sync_mode = self.sync_mode
        take = self.recorded() if keep else None
        for o, co in zip(self.cloths, self.rest):
            o.data.vertices.foreach_set("co", co)
            o.data.update()
            cache = o.modifiers.get("NewtonCache")
            if cache:
                cache.show_viewport = True
        if take is None:
            return 0
        job_mod = import_job_module(prefs().repo_root)
        start = 0
        for i, n in enumerate(self.sizes):
            job_mod.save_result(self.job_dir, i, take[:, start : start + n])
            start += n
        attach_results(context, job_mod, self.job_dir, [o.name for o in self.cloths])
        return len(take)


_live = None


@bpy.app.handlers.persistent
def _live_frame_handler(scene, depsgraph):
    if _live is not None and scene == _live.scene:
        _live.on_frame(scene, depsgraph)


class NEWTON_OT_live(bpy.types.Operator):
    bl_idname = "newton.live"
    bl_label = "Live"
    bl_description = "Simulate while the timeline plays. Move colliders during playback and the cloth reacts. Stop keeps the take as a cache"

    stop: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})
    keep: bpy.props.BoolProperty(default=True, options={"SKIP_SAVE"})

    def execute(self, context):
        global _live
        settings = context.scene.newton
        if self.stop:
            if _live is None:
                return {"CANCELLED"}
            if context.screen.is_animation_playing:
                bpy.ops.screen.animation_cancel(restore_frame=False)
            frames = _live.stop(context, self.keep)
            _live = None
            if _live_frame_handler in bpy.app.handlers.frame_change_post:
                bpy.app.handlers.frame_change_post.remove(_live_frame_handler)
            settings.status = f"Live stopped, kept {frames} frames as a cache" if frames else "Live stopped"
            return {"FINISHED"}
        if _live is not None:
            self.report({"WARNING"}, "Live is already running")
            return {"CANCELLED"}
        if settings.solver not in LIVE_SOLVERS:
            self.report({"ERROR"}, f"Live mode supports {', '.join(LIVE_SOLVERS)} for now")
            return {"CANCELLED"}
        try:
            context.scene.frame_set(context.scene.frame_start)
            job_mod, job_dir, cloth_names = export_job(context, live=True)
            settings.status = "Starting the live worker..."
            _live = LiveSession(context, job_mod, job_dir, cloth_names)
        except Exception as error:
            _live = None
            self.report({"ERROR"}, str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__)
            return {"CANCELLED"}
        bpy.app.handlers.frame_change_post.append(_live_frame_handler)
        settings.status = "Live: press Play, move colliders while it plays"
        return {"FINISHED"}


class NEWTON_PT_panel(bpy.types.Panel):
    bl_label = "Newton"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Newton"

    def draw(self, context):
        layout, settings = self.layout, context.scene.newton
        layout.prop(settings, "solver")
        layout.prop(settings, "device")
        if settings.device not in SUPPORTED_DEVICES[settings.solver]:
            layout.label(text=f"This solver runs on: {', '.join(SUPPORTED_DEVICES[settings.solver])}", icon="ERROR")
        row = layout.row()
        row.prop(settings, "iterations")
        row.prop(settings, "substeps")
        layout.prop(settings, "self_contact")
        layout.prop(settings, "cache_dir")
        obj = context.active_object
        if obj is not None and obj.type == "MESH":
            box = layout.box()
            box.label(text=obj.name)
            box.prop(obj, "newton_role", text="Role")
            if obj.newton_role == "CLOTH":
                box.label(text="Pins: vertex group named 'Pin'")
        layout.operator(NEWTON_OT_bake.bl_idname, icon="PHYSICS")
        if _live is None:
            layout.operator(NEWTON_OT_live.bl_idname, text="Live", icon="PLAY")
        else:
            row = layout.row(align=True)
            row.operator(NEWTON_OT_live.bl_idname, text="Stop Live (keep take)", icon="SNAP_FACE").stop = True
            op = row.operator(NEWTON_OT_live.bl_idname, text="Discard", icon="X")
            op.stop, op.keep = True, False
            layout.label(text=f"{_live.ms:.0f} ms/frame" + (f"  Error: {_live.error}" if _live.error else ""))
        row = layout.row()
        row.operator(NEWTON_OT_export_job.bl_idname, icon="EXPORT")
        row.operator(NEWTON_OT_import_result.bl_idname, icon="IMPORT")
        if settings.status:
            layout.label(text=settings.status)


CLASSES = (NewtonBlenderPreferences, NewtonSceneSettings, NEWTON_OT_export_job, NEWTON_OT_import_result, NEWTON_OT_bake, NEWTON_OT_live, NEWTON_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.newton = bpy.props.PointerProperty(type=NewtonSceneSettings)
    bpy.types.Object.newton_role = bpy.props.EnumProperty(name="Newton role", items=ROLE_ITEMS)


def unregister():
    global _live
    if _live is not None:
        _live.stop(bpy.context, False)
        _live = None
    if _live_frame_handler in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(_live_frame_handler)
    del bpy.types.Object.newton_role
    del bpy.types.Scene.newton
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
