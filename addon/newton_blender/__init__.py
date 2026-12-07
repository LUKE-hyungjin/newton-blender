# SPDX-License-Identifier: GPL-3.0-or-later
"""Newton Blender: bake cloth with Newton or NeDO in an external worker process and play it back with Mesh Cache."""

import json
import os
import pathlib
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import time

import bmesh
import bpy
import numpy as np

SOLVER_ITEMS = [
    # Blender saves enums by number, so each item keeps a fixed number when the list changes.
    # NeDO keeps number 1. Number 0 was "NeDO (NVIDIA GPU)" before both NeDO entries became one solver.
    ("nedo", "NeDO", "Neural Deformable Optimizer. Metal runs NeDO-Metal on the Apple GPU; CUDA runs the official code", "", 1),
    ("newton_vbd", "Newton VBD", "Newton's Vertex Block Descent cloth solver", "", 3),
    # Number 4 was Newton XPBD, removed because Newton 1.8's XPBD cloth springs diverge. Don't reuse it.
]
SUPPORTED_DEVICES = {
    "nedo": ("metal", "cuda"),
    "newton_vbd": ("cpu", "metal", "cuda"),
}
DEVICE_ITEMS = [
    ("cpu", "CPU", "Run on the CPU", "", 0),
    ("metal", "Metal (Apple GPU)", "Run on the Apple GPU", "", 1),
    ("cuda", "CUDA (NVIDIA GPU)", "Run on an NVIDIA GPU", "", 2),
]


ADDON_DIR = pathlib.Path(__file__).resolve().parent
# The add-on is linked from addon/newton_blender in a newton-blender checkout, and the worker lives next to it.
CHECKOUT = ADDON_DIR.parents[1]
# Environments made by the setup script, relative to the checkout.
SETUP_SCRIPT = "scripts/setup_windows_native.ps1" if sys.platform == "win32" else "scripts/setup_mac.sh"
if sys.platform == "win32":
    # Made by scripts/setup_windows_native.ps1.
    _WINDOWS_PYTHON = ".envs/windows/Scripts/python.exe"
    DEFAULT_PYTHONS = {"nedo_official": _WINDOWS_PYTHON, "newton_vbd": _WINDOWS_PYTHON}
else:
    DEFAULT_PYTHONS = {
        "nedo_metal": ".envs/nedo-metal/.venv/bin/python",
        "newton_vbd": ".envs/newton/bin/python",
    }
DEFAULT_NEDO_ROOT = ".envs/nedo"


def prefs():
    return bpy.context.preferences.addons[__package__].preferences


def repo_root():
    if prefs().repo_root:
        return pathlib.Path(bpy.path.abspath(prefs().repo_root))
    if (CHECKOUT / "worker" / "run.py").exists():
        return CHECKOUT
    raise ValueError("Can't find the newton-blender checkout. Set it in the add-on preferences")


def worker_python(solver):
    explicit = getattr(prefs(), f"python_{solver}", "")
    if explicit:
        return bpy.path.abspath(explicit)
    default = repo_root() / DEFAULT_PYTHONS.get(solver, "missing")
    if default.exists():
        return str(default)
    setup = SETUP_SCRIPT
    raise ValueError(f"No Python environment for {solver}. Run {setup}, or set one in the add-on preferences")


# Inside WSL, scripts/setup_wsl.sh puts one environment and the official NeDO code under ~/.newton-blender.
WSL_EXE = "wsl.exe"
WSL_PYTHON = "$HOME/.newton-blender/env/bin/python"
WSL_NEDO_ROOT = "$HOME/.newton-blender/nedo"


def to_wsl_path(path) -> str:
    """C:\\Users\\x\\job -> /mnt/c/Users/x/job. POSIX paths pass through."""
    text = str(path)
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", text)
    if not match:
        return text
    return f"/mnt/{match.group(1).lower()}/" + match.group(2).replace("\\", "/")


def worker_command(solver, script, job_dir):
    """The argv and environment that start worker/<script> for a job, directly or inside WSL."""
    p = prefs()
    worker = repo_root() / "worker" / script
    if p.use_wsl:
        python = getattr(p, f"python_{solver}") or WSL_PYTHON
        nedo_root = p.nedo_root or WSL_NEDO_ROOT
        # Unquoted $HOME expands in bash; paths from Windows are quoted.
        command = f'NEDO_ROOT="{nedo_root}" exec "{python}" {shlex.quote(to_wsl_path(worker))} {shlex.quote(to_wsl_path(job_dir))}'
        distro = ["-d", p.wsl_distro] if p.wsl_distro else []
        return [WSL_EXE, *distro, "-e", "bash", "-lc", command], dict(os.environ)
    env = dict(os.environ)
    if p.nedo_root:
        env["NEDO_ROOT"] = bpy.path.abspath(p.nedo_root)
    elif (repo_root() / DEFAULT_NEDO_ROOT).exists():
        env["NEDO_ROOT"] = str(repo_root() / DEFAULT_NEDO_ROOT)
    return [worker_python(solver), str(worker), str(job_dir)], env


class NewtonBlenderPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    repo_root: bpy.props.StringProperty(name="newton-blender checkout", subtype="DIR_PATH", description="Folder that holds worker/run.py")
    nedo_root: bpy.props.StringProperty(name="NeDO checkout", subtype="DIR_PATH", description="Official NeDO repository, used for NeDO on CUDA")
    python_newton_vbd: bpy.props.StringProperty(name="Python for Newton VBD", subtype="FILE_PATH", description="Environment with newton and warp (plus warp-metal for Metal)")
    python_nedo_official: bpy.props.StringProperty(name="Python for NeDO (official)", subtype="FILE_PATH", description="Environment with torch, Triton and Warp for the official NeDO code, used for NeDO on CUDA")
    python_nedo_metal: bpy.props.StringProperty(name="Python for NeDO-Metal", subtype="FILE_PATH", description="NeDO-Metal's uv environment")
    use_wsl: bpy.props.BoolProperty(
        name="Run workers in WSL",
        default=False,
        description="Start solvers inside WSL2 (Linux on Windows). scripts/setup_windows.ps1 turns this on; the native setup leaves it off",
    )
    wsl_distro: bpy.props.StringProperty(name="WSL distribution", description="Empty uses the default distribution")

    def draw(self, context):
        self.layout.prop(self, "use_wsl")
        if self.use_wsl:
            self.layout.prop(self, "wsl_distro")
            self.layout.label(text="Paths below are inside WSL. Leave them empty to use what scripts/setup_wsl.sh made")
        else:
            self.layout.label(text=f"Leave these empty to use the checkout and the environments made by {SETUP_SCRIPT}")
        nedo = ("python_nedo_metal",) if sys.platform == "darwin" else ("nedo_root", "python_nedo_official")
        for name in ("repo_root", *nedo, "python_newton_vbd"):
            self.layout.prop(self, name)


class NewtonSceneSettings(bpy.types.PropertyGroup):
    solver: bpy.props.EnumProperty(name="Solver", items=SOLVER_ITEMS, default="nedo")
    device: bpy.props.EnumProperty(name="Device", items=DEVICE_ITEMS, default="metal" if sys.platform == "darwin" else "cuda")
    substeps: bpy.props.IntProperty(name="Substeps", default=5, min=1, description="Solver steps per frame (NeDO uses its own 300 Hz step)")
    iterations: bpy.props.IntProperty(name="Iterations", default=20, min=1, description="Solver iterations per step. Fewer is faster; NeDO needs about 20 where cloth is squeezed between colliders")
    self_contact: bpy.props.BoolProperty(name="Self contact", default=True)
    cache_dir: bpy.props.StringProperty(
        name="Cache folder",
        subtype="DIR_PATH",
        default="",
        description="Where bakes are written. Empty: a newton_cache folder next to the .blend file, or the system temp folder if the file isn't saved",
    )
    status: bpy.props.StringProperty(name="Status", default="")
    cloth_size: bpy.props.FloatProperty(name="Size", default=1.0, min=0.3, soft_max=5.0, unit="LENGTH", description="Width of the sheet that Add Cloth makes")
    cloth_resolution: bpy.props.IntProperty(name="Vertices per Side", default=48, min=8, max=256, description="More vertices give finer folds but simulate slower")
    cloth_height: bpy.props.FloatProperty(name="Height", default=0.8, unit="LENGTH", description="How far above the 3D cursor Add Cloth puts the sheet")


# What each object is to Newton. Blender saves enums by number; the first three keep their original numbers.
TYPE_ITEMS = [
    ("NONE", "None", "Not part of the simulation", "BLANK1", 0),
    ("CLOTH", "Cloth", "A sheet the solver simulates", "MOD_CLOTH", 1),
    ("COLLIDER", "Collider", "An obstacle that follows its animation", "MOD_PHYSICS", 2),
    ("RIGID_BODY", "Rigid Body (coming soon)", "A solid that moves as one piece. Not simulated yet", "RIGID_BODY", 4),
    ("SOFT_BODY", "Soft Body (coming soon)", "A solid that deforms. Not simulated yet", "MOD_SOFT", 3),
]
TYPE_NAMES = {"CLOTH": "cloth", "COLLIDER": "collider", "RIGID_BODY": "rigid body", "SOFT_BODY": "soft body"}
TYPE_PLURALS = {"CLOTH": "cloths", "COLLIDER": "colliders", "RIGID_BODY": "rigid bodies", "SOFT_BODY": "soft bodies"}
# Which simulated types each solver handles. Colliders work with every solver.
SOLVER_TYPES = {"nedo": {"CLOTH"}, "newton_vbd": {"CLOTH"}}


def backend(settings):
    """The worker backend for the chosen solver and device. NeDO has one implementation per GPU vendor."""
    if settings.solver == "nedo":
        return "nedo_metal" if settings.device == "metal" else "nedo_official"
    return settings.solver
SIMULATED_TYPES = set().union(*SOLVER_TYPES.values())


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
    group = obj.vertex_groups.get(obj.newton_pin_group)
    if group is None:
        return np.zeros(0, np.int32)
    return np.array([v.index for v in obj.data.vertices if any(g.group == group.index and g.weight > 0.5 for g in v.groups)], np.int32)


def write_pc2(path, frames):
    with open(path, "wb") as f:
        f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, frames.shape[1], 1.0, 1.0, frames.shape[0]))
        f.write(frames.astype("<f4").tobytes())


def import_job_module():
    worker = str(repo_root() / "worker")
    if worker not in sys.path:
        sys.path.insert(0, worker)
    import job

    return job


def type_counts(scene):
    counts = {}
    for o in scene.objects:
        if o.type == "MESH" and o.newton_role != "NONE":
            counts[o.newton_role] = counts.get(o.newton_role, 0) + 1
    return counts


def describe_counts(counts):
    if not counts:
        return "Nothing in the simulation yet"
    order = [t for t, *_ in TYPE_ITEMS if t in counts]
    return ", ".join(f"{counts[t]} {TYPE_NAMES[t] if counts[t] == 1 else TYPE_PLURALS[t]}" for t in order)


def scene_objects(scene):
    meshes = [o for o in scene.objects if o.type == "MESH"]
    return [o for o in meshes if o.newton_role == "CLOTH"], [o for o in meshes if o.newton_role == "COLLIDER"]


def is_stand_in(obj):
    return obj.parent is not None and obj.name.startswith(f"{obj.parent.name}_collider")


def solver_colliders(scene):
    """The meshes the solver collides with. NeDO needs closed meshes, so it gets the stand-ins. Newton VBD handles open
    meshes, so it gets the visible mesh each stand-in follows, which has far fewer triangles."""
    colliders = scene_objects(scene)[1]
    if scene.newton.solver == "nedo":
        return colliders
    return [o.parent if is_stand_in(o) else o for o in colliders]


def mesh_report(obj, depsgraph=None):
    """Topology facts about the mesh the solver will see: the base mesh for cloth, the evaluated mesh otherwise."""
    source = obj.evaluated_get(depsgraph) if depsgraph else obj
    mesh = source.to_mesh() if depsgraph else source.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    faces_per_edge = [len(e.link_faces) for e in bm.edges]
    lengths = [e.calc_length() for e in bm.edges]
    report = {
        "boundary": sum(n == 1 for n in faces_per_edge),
        "nonmanifold": sum(n > 2 for n in faces_per_edge),
        "verts": len(bm.verts),
        "mean_edge": float(np.mean(lengths)) * max(obj.matrix_world.to_scale()) if lengths else 0.0,
    }
    bm.free()
    if depsgraph:
        source.to_mesh_clear()
    return report


def preflight(context, here=True):
    """Check the scene before a bake. Returns (errors, warnings), each a list of sentences for the user.
    here=False checks a job that will run on another machine, so the device need not exist on this one."""
    scene, settings = context.scene, context.scene.newton
    errors, warnings = [], []
    if settings.device not in SUPPORTED_DEVICES[settings.solver]:
        errors.append(f"This solver runs on {', '.join(SUPPORTED_DEVICES[settings.solver])}. Change Device")
    elif here and settings.device == "metal" and sys.platform != "darwin":
        errors.append("Metal is the Apple GPU and only exists on Macs. Choose CUDA (NVIDIA GPU) as the Device")
    elif here and settings.device == "cuda" and sys.platform == "darwin":
        errors.append("Macs have no NVIDIA GPU. Choose Metal as the Device, or use Run Elsewhere > Export Job to bake on an NVIDIA PC")
    cloths, colliders = scene_objects(scene)
    counts = type_counts(scene)
    for kind in counts:
        if kind not in SIMULATED_TYPES and kind != "COLLIDER":
            warnings.append(f"Ignoring {describe_counts({kind: counts[kind]})}: {TYPE_PLURALS[kind]} are coming in a later release")
        elif kind in SIMULATED_TYPES and kind not in SOLVER_TYPES[settings.solver]:
            errors.append(f"This solver doesn't simulate {TYPE_PLURALS[kind]}. Pick another solver")
    if not cloths:
        errors.append("Nothing to simulate. Press Add Cloth, or set a mesh's Newton Type to Cloth")
    nedo = settings.solver.startswith("nedo")
    if scene.render.fps_base != 1.0:
        errors.append("Fractional frame rates (such as 29.97) aren't supported yet. Use a whole number in Output > Format")
    if backend(settings) == "nedo_metal" and not colliders:
        errors.append("NeDO (Apple GPU) needs at least one collider, such as a floor. Select a mesh and press Make Collider")
    depsgraph = context.evaluated_depsgraph_get()
    for o in colliders:
        r = mesh_report(o, depsgraph)
        if nedo and (r["boundary"] or r["nonmanifold"]):
            errors.append(f"Collider '{o.name}' is not a closed mesh, so NeDO can't tell inside from outside. Select it and press Make Collider")
    for o in cloths:
        r = mesh_report(o)
        if r["nonmanifold"]:
            errors.append(f"Cloth '{o.name}' has edges shared by more than two faces. Use a single sheet of faces")
        size = max(o.dimensions)
        if nedo and size < 0.3:
            warnings.append(f"Cloth '{o.name}' is {size:.2f} m across. NeDO was trained on garments and converges poorly below about 0.3 m")
        if r["mean_edge"] > 0.05:
            warnings.append(f"Cloth '{o.name}' is coarse ({r['mean_edge'] * 100:.0f} cm edges, about 2 cm works well). In Edit Mode, select all and right-click > Subdivide")
    return errors, warnings


def report_warnings(operator, context):
    for warning in preflight(context)[1]:
        operator.report({"WARNING"}, warning)


# Stand-in voxel size as a fraction of the object's size, and how far its surface is pushed out, in voxels.
STAND_IN_RESOLUTION = 120.0
STAND_IN_GROW = 0.5


def voxel_proxy(obj, context):
    """A hidden, closed stand-in for an open collider: voxel-remeshed, parented to the original."""
    depsgraph = context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
    proxy = bpy.data.objects.new(f"{obj.name}_collider", mesh)
    for collection in obj.users_collection:
        collection.objects.link(proxy)
    proxy.parent = obj
    proxy.matrix_parent_inverse.identity()
    proxy.matrix_basis.identity()
    co = np.array([v.co[:] for v in mesh.vertices])
    local_size = float(np.ptp(co, axis=0).max())
    voxel = max(local_size / STAND_IN_RESOLUTION, 1e-4)
    solidify = proxy.modifiers.new("Close", "SOLIDIFY")
    # Thicken behind the surface (against the normals) so the outer surface stays where the user put it.
    solidify.thickness, solidify.offset = voxel * 1.5, -1.0
    if is_flat(co, local_size):
        # A flat mesh (a floor, a wall) is already closed by Solidify's rim, with its top exactly where it was.
        # Remeshing it would only lift the top by a fraction of a large voxel.
        solidify.thickness = local_size / 60.0
        solidify.use_rim = True
    else:
        add_remesh(proxy, voxel)
    proxy.display_type, proxy.hide_render = "WIRE", True
    proxy.newton_role = "COLLIDER"
    # Hidden with the eye (not the monitor icon), so the depsgraph still evaluates its remesh for the solver.
    proxy.hide_set(True)
    return proxy


def is_flat(co, size):
    """True when all vertices lie in one plane, to a millionth of the object's size."""
    centered = co - co.mean(axis=0)
    return len(co) >= 3 and np.linalg.svd(centered, compute_uv=False)[-1] <= 1e-6 * size * np.sqrt(len(co))


def add_remesh(proxy, voxel):
    remesh = proxy.modifiers.new("Remesh", "REMESH")
    remesh.mode, remesh.voxel_size = "VOXEL", voxel
    # Voxel remeshing shaves thin features (brows, ears) by up to a voxel, and cloth rests on the stand-in, so the
    # visible mesh would poke through it. Pushing the surface out by part of a voxel keeps the original inside.
    grow = proxy.modifiers.new("Enclose", "DISPLACE")
    grow.mid_level, grow.strength = 0.0, voxel * STAND_IN_GROW


DEFORMING = {"ARMATURE", "CLOTH", "SOFT_BODY", "SHRINKWRAP", "SURFACE_DEFORM", "MESH_DEFORM", "LATTICE", "HOOK", "NODES", "WAVE", "DISPLACE", "SMOOTH", "CORRECTIVE_SMOOTH"}


class NEWTON_OT_add_cloth(bpy.types.Operator):
    bl_idname = "newton.add_cloth"
    bl_label = "Add Cloth"
    bl_description = "Add a square sheet above the 3D cursor, marked as Cloth. Set its size and resolution above the button"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.newton
        location = context.scene.cursor.location.copy()
        location.z += settings.cloth_height
        n = settings.cloth_resolution
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=n - 1, y_subdivisions=n - 1, size=settings.cloth_size, location=location)
        obj = context.active_object
        obj.name = "Cloth"
        for polygon in obj.data.polygons:
            polygon.use_smooth = True
        obj.newton_role = "CLOTH"
        return {"FINISHED"}


class NEWTON_OT_make_collider(bpy.types.Operator):
    bl_idname = "newton.make_collider"
    bl_label = "Make Collider"
    bl_description = "Mark the selected meshes as colliders. Open meshes get a hidden closed stand-in that follows them"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        depsgraph = context.evaluated_depsgraph_get()
        made, proxied = 0, []
        for obj in [o for o in context.selected_objects if o.type == "MESH" and not o.name.endswith("_collider")]:
            for child in [c for c in obj.children if c.name.startswith(f"{obj.name}_collider")]:
                bpy.data.objects.remove(child)
            r = mesh_report(obj, depsgraph)
            if not (r["boundary"] or r["nonmanifold"]):
                obj.newton_role = "COLLIDER"
                made += 1
                continue
            deforming = [m.type for m in obj.modifiers if m.type in DEFORMING] or (["SHAPE_KEYS"] if obj.data.shape_keys else [])
            if deforming:
                self.report({"ERROR"}, f"'{obj.name}' is open and deforms ({deforming[0].lower()}). Close its holes in Edit Mode, then try again")
                return {"CANCELLED"}
            voxel_proxy(obj, context)
            obj.newton_role = "NONE"
            proxied.append(obj.name)
            made += 1
        if not made:
            self.report({"WARNING"}, "Select one or more meshes first")
            return {"CANCELLED"}
        if proxied:
            self.report({"INFO"}, f"Added closed stand-ins for {', '.join(proxied)}")
        return {"FINISHED"}


class NEWTON_OT_pin_selected(bpy.types.Operator):
    bl_idname = "newton.pin_selected"
    bl_label = "Pin Selected Vertices"
    bl_description = "In Edit Mode, hold the selected cloth vertices in place (adds them to the cloth's pin group)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        obj = context.edit_object
        bpy.ops.object.mode_set(mode="OBJECT")
        name = obj.newton_pin_group or "Pin"
        obj.newton_pin_group = name
        group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
        selected = [v.index for v in obj.data.vertices if v.select]
        group.add(selected, 1.0, "REPLACE")
        bpy.ops.object.mode_set(mode="EDIT")
        self.report({"INFO"}, f"Pinned {len(selected)} vertices")
        return {"FINISHED"}


def export_job(context, live=False, here=True):
    """Write the scene as a job directory. Returns (job_module, job_dir, cloth_names), or raises ValueError.
    A live job holds only the first frame of each collider; the live worker receives the rest frame by frame.
    here=False writes a job for another machine (Export Job)."""
    scene, settings = context.scene, context.scene.newton
    errors, _ = preflight(context, here)
    if errors:
        raise ValueError(errors[0])
    job_mod = import_job_module()
    cloths, colliders = scene_objects(scene)[0], solver_colliders(scene)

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
        solver=backend(settings),
        device=settings.device,
        frames=frame_end - frame_start,
        fps=scene.render.fps,
        substeps=settings.substeps,
        iterations=settings.iterations,
        self_contact=settings.self_contact,
    )
    if settings.cache_dir:
        cache = pathlib.Path(bpy.path.abspath(settings.cache_dir))
    elif bpy.data.filepath:
        cache = pathlib.Path(bpy.data.filepath).parent / "newton_cache"
    else:
        cache = pathlib.Path(tempfile.gettempdir()) / "newton_cache"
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
            _, job_dir, _ = export_job(context, here=False)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        report_warnings(self, context)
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
        if not (job_dir / "blender.json").exists():
            self.report({"ERROR"}, f"{job_dir} is not a job folder made by Export Job")
            return {"CANCELLED"}
        job_mod = import_job_module()
        progress = job_mod.read_progress(job_dir) or {}
        if progress.get("status") != "done":
            self.report({"ERROR"}, f"{job_dir} has no finished result (status: {progress.get('status')})")
            return {"CANCELLED"}
        names = json.loads((job_dir / "blender.json").read_text())["cloths"]
        attach_results(context, job_mod, job_dir, names)
        context.scene.newton.status = f"Imported, {progress['ms_per_frame']:.0f} ms/frame"
        return {"FINISHED"}


_bake_progress = None


class NEWTON_OT_delete_bake(bpy.types.Operator):
    bl_idname = "newton.delete_bake"
    bl_label = "Delete Bake"
    bl_description = "Remove the baked result from the cloth objects. The cache files stay on disk"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        removed = 0
        for obj in scene_objects(context.scene)[0]:
            cache = obj.modifiers.get("NewtonCache")
            if cache:
                obj.modifiers.remove(cache)
                removed += 1
        context.scene.newton.status = ""
        self.report({"INFO"}, f"Removed the bake from {removed} cloth object" + ("" if removed == 1 else "s"))
        return {"FINISHED"}


class NEWTON_OT_bake(bpy.types.Operator):
    bl_idname = "newton.bake"
    bl_label = "Bake"
    bl_description = "Export the scene, run the solver in a worker process and attach the result as Mesh Cache"

    wait: bpy.props.BoolProperty(name="Wait", default=False, description="Block until the worker finishes (for scripts and background mode)")

    _timer = None
    _process = None

    def execute(self, context):
        settings = context.scene.newton
        try:
            job_mod, job_dir, cloth_names = export_job(context)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        report_warnings(self, context)

        try:
            argv, env = worker_command(backend(settings), "run.py", job_dir)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        with open(job_dir / "worker.log", "w") as log:
            NEWTON_OT_bake._process = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.job_dir, self.cloth_names, self.job_mod = job_dir, cloth_names, job_mod
        settings.status = ""
        global _bake_progress
        _bake_progress = {"frame": 0, "frames": context.scene.frame_end - context.scene.frame_start, "ms": 0.0}
        if self.wait:
            NEWTON_OT_bake._process.wait()
            _bake_progress = None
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
        context.workspace.status_text_set(f"Newton: starting {backend(settings)}...")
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
            _bake_progress.update(frame=progress["frame"], ms=progress["ms_per_frame"])
            done = progress["frame"] / max(progress["frames"], 1)
            context.workspace.status_text_set(
                f"Newton: baking frame {progress['frame']}/{progress['frames']} ({done:.0%}), {progress['ms_per_frame']:.0f} ms/frame. Esc stops"
            )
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
        global _bake_progress
        _bake_progress = None
        context.workspace.status_text_set(None)
        context.window_manager.event_timer_remove(self._timer)
        context.scene.newton.status = status
        for area in context.screen.areas:
            area.tag_redraw()
        return {"FINISHED"}



class LiveSession:
    """A running live worker. Each forward frame step sends the colliders and puts the returned cloth on the meshes."""

    def __init__(self, context, job_mod, job_dir, cloth_names):
        scene = context.scene
        self.scene = scene
        self.cloths = [scene.objects[n] for n in cloth_names]
        self.colliders = solver_colliders(scene)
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
        argv, env = worker_command(backend(context.scene.newton), "live.py", job_dir)
        self.log = open(job_dir / "live.log", "w")
        self.process = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)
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
        bodies = [world_verts(o, depsgraph, True) for o in self.colliders]
        bodies = np.concatenate(bodies).astype("<f4") if bodies else np.zeros((0, 3), "<f4")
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
        job_mod = import_job_module()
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
        try:
            context.scene.frame_set(context.scene.frame_start)
            job_mod, job_dir, cloth_names = export_job(context, live=True)
            settings.status = "Starting the live worker..."
            report_warnings(self, context)
            _live = LiveSession(context, job_mod, job_dir, cloth_names)
        except Exception as error:
            _live = None
            self.report({"ERROR"}, str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__)
            return {"CANCELLED"}
        bpy.app.handlers.frame_change_post.append(_live_frame_handler)
        settings.status = "Live: press Play, move colliders while it plays"
        return {"FINISHED"}


def has_bake(scene):
    return any(o.modifiers.get("NewtonCache") for o in scene_objects(scene)[0])


def draw_solver(layout, settings):
    layout.prop(settings, "solver")
    handles = ", ".join(TYPE_NAMES[t] for t, *_ in TYPE_ITEMS if t in SOLVER_TYPES[settings.solver])
    layout.label(text=f"Simulates: {handles}", icon="INFO")
    layout.prop(settings, "device")
    if settings.device not in SUPPORTED_DEVICES[settings.solver]:
        layout.label(text=f"This solver runs on {', '.join(SUPPORTED_DEVICES[settings.solver])}", icon="ERROR")


def draw_run(layout, context):
    """Bake and Live controls, shared by the Scene properties and the sidebar."""
    scene, settings = context.scene, context.scene.newton
    if _bake_progress is not None:
        done = _bake_progress["frame"] / max(_bake_progress["frames"], 1)
        layout.progress(factor=done, text=f"Baking frame {_bake_progress['frame']}/{_bake_progress['frames']}, {_bake_progress['ms']:.0f} ms/frame. Esc stops")
        return
    if _live is not None:
        layout.label(text="Live: press Play and move colliders", icon="REC")
        row = layout.row(align=True)
        row.operator(NEWTON_OT_live.bl_idname, text="Stop and Keep", icon="CHECKMARK").stop = True
        op = row.operator(NEWTON_OT_live.bl_idname, text="Discard", icon="X")
        op.stop, op.keep = True, False
        if _live.error:
            layout.label(text=_live.error, icon="ERROR")
        return
    col = layout.column(align=True)
    col.scale_y = 1.3
    row = col.row(align=True)
    row.operator(NEWTON_OT_bake.bl_idname, text="Bake", icon="FILE_CACHE")
    sub = row.row(align=True)
    sub.enabled = has_bake(scene)
    sub.operator(NEWTON_OT_delete_bake.bl_idname, text="Delete Bake", icon="TRASH")
    live = col.row(align=True)
    live.operator(NEWTON_OT_live.bl_idname, text="Live", icon="PLAY")
    if settings.status:
        layout.label(text=settings.status)


class NEWTON_PT_object(bpy.types.Panel):
    """Per-object role, in Properties > Physics, next to Blender's own Cloth and Collision."""

    bl_label = "Newton"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "physics"

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def draw(self, context):
        obj, layout = context.object, self.layout
        layout.prop(obj, "newton_role", text="Type")
        kind = obj.newton_role
        if is_stand_in(obj) and kind == "COLLIDER":
            layout.label(text=f"Closed stand-in that follows '{obj.parent.name}'", icon="LINKED")
        elif kind == "CLOTH":
            box = layout.box()
            box.prop_search(obj, "newton_pin_group", obj, "vertex_groups", text="Pin Group")
            box.operator(NEWTON_OT_pin_selected.bl_idname, icon="PINNED")
            r = mesh_report(obj)
            box.label(text=f"{r['verts']} vertices, {r['mean_edge'] * 100:.1f} cm edges, {max(obj.dimensions):.2f} m across")
        elif kind == "COLLIDER":
            r = mesh_report(obj, context.evaluated_depsgraph_get())
            if r["boundary"] or r["nonmanifold"]:
                layout.label(text="Open mesh. NeDO needs a closed collider", icon="ERROR")
                layout.operator(NEWTON_OT_make_collider.bl_idname, text="Add Closed Stand-in", icon="MOD_REMESH")
            else:
                layout.label(text="Closed mesh", icon="CHECKMARK")
        elif kind not in SIMULATED_TYPES and kind != "NONE":
            layout.label(text=f"{TYPE_PLURALS[kind].capitalize()} are coming in a later release. Ignored for now", icon="INFO")


class NEWTON_PT_scene(bpy.types.Panel):
    """Solver-wide settings and the bake, in Properties > Scene."""

    bl_label = "Newton World"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "scene"

    def draw(self, context):
        layout, settings = self.layout, context.scene.newton
        layout.use_property_split = True
        layout.label(text=describe_counts(type_counts(context.scene)), icon="OUTLINER_OB_MESH")
        draw_solver(layout, settings)


class NEWTON_PT_scene_quality(bpy.types.Panel):
    bl_label = "Quality"
    bl_parent_id = "NEWTON_PT_scene"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "scene"

    def draw(self, context):
        layout, settings = self.layout, context.scene.newton
        layout.use_property_split = True
        layout.prop(settings, "iterations")
        if settings.solver.startswith("newton"):
            layout.prop(settings, "substeps")
        if backend(settings) != "nedo_metal":
            layout.prop(settings, "self_contact")


class NEWTON_PT_scene_cache(bpy.types.Panel):
    bl_label = "Cache"
    bl_parent_id = "NEWTON_PT_scene"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "scene"

    def draw(self, context):
        layout, scene = self.layout, context.scene
        col = layout.column(align=True)
        col.use_property_split = True
        col.prop(scene, "frame_start", text="Simulation Start")
        col.prop(scene, "frame_end", text="End")
        col.prop(scene.newton, "cache_dir")
        if not bpy.data.filepath:
            layout.label(text="Save the file to keep caches next to it", icon="INFO")
        draw_run(layout, context)


class NEWTON_PT_scene_advanced(bpy.types.Panel):
    bl_label = "Run Elsewhere"
    bl_parent_id = "NEWTON_PT_scene"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "scene"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        self.layout.label(text="Bake on another machine, such as an NVIDIA PC")
        row = self.layout.row(align=True)
        row.operator(NEWTON_OT_export_job.bl_idname, icon="EXPORT")
        row.operator(NEWTON_OT_import_result.bl_idname, icon="IMPORT")


class NEWTON_PT_sidebar(bpy.types.Panel):
    """Quick setup and run in the 3D Viewport sidebar, so nothing has to be selected first."""

    bl_label = "Newton"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Newton"

    def draw(self, context):
        layout, settings = self.layout, context.scene.newton

        box = layout.box()
        box.label(text="Add", icon="ADD")
        col = box.column(align=True)
        col.prop(settings, "cloth_size")
        col.prop(settings, "cloth_resolution")
        col.label(text=f"{settings.cloth_size / (settings.cloth_resolution - 1) * 100:.1f} cm spacing, {settings.cloth_resolution ** 2} vertices")
        col.operator(NEWTON_OT_add_cloth.bl_idname, text="Cloth", icon="MOD_CLOTH")
        box.label(text="Rigid and soft bodies: coming soon", icon="TIME")

        box = layout.box()
        box.label(text="Selected Objects", icon="RESTRICT_SELECT_OFF")
        box.operator(NEWTON_OT_make_collider.bl_idname, text="Make Collider", icon="MOD_PHYSICS")
        obj = context.active_object
        if obj is not None and obj.type == "MESH":
            box.prop(obj, "newton_role", text=obj.name)

        box = layout.box()
        box.label(text=describe_counts(type_counts(context.scene)), icon="WORLD")
        draw_solver(box, settings)
        draw_run(box, context)


CLASSES = (
    NewtonBlenderPreferences,
    NewtonSceneSettings,
    NEWTON_OT_add_cloth,
    NEWTON_OT_make_collider,
    NEWTON_OT_pin_selected,
    NEWTON_OT_export_job,
    NEWTON_OT_import_result,
    NEWTON_OT_delete_bake,
    NEWTON_OT_bake,
    NEWTON_OT_live,
    NEWTON_PT_object,
    NEWTON_PT_scene,
    NEWTON_PT_scene_quality,
    NEWTON_PT_scene_cache,
    NEWTON_PT_scene_advanced,
    NEWTON_PT_sidebar,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.newton = bpy.props.PointerProperty(type=NewtonSceneSettings)
    bpy.types.Object.newton_role = bpy.props.EnumProperty(name="Newton Type", items=TYPE_ITEMS, description="What this object is to the Newton simulation")
    bpy.types.Object.newton_pin_group = bpy.props.StringProperty(name="Pin Group", default="", description="Vertex group whose vertices stay where they are. Pin Selected Vertices creates one named Pin")


def unregister():
    global _live
    if _live is not None:
        _live.stop(bpy.context, False)
        _live = None
    if _live_frame_handler in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(_live_frame_handler)
    del bpy.types.Object.newton_pin_group
    del bpy.types.Object.newton_role
    del bpy.types.Scene.newton
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
