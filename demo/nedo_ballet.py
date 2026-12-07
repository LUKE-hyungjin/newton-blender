# SPDX-License-Identifier: GPL-3.0-or-later
"""Demo scene: NeDO's "ballet" example (two garments on a dancing body), built in Blender and baked through the add-on.

Build and bake headless on the Apple GPU:
    Blender -b --factory-startup --python demo/nedo_ballet.py -- <sequence_dir> <out.blend> [seconds]
<sequence_dir> holds garment.npz and body.npz from the authors' nedo-examples.zip (nedo-examples/ballet). The data
is not in this repository. Its motion comes from AMASS, which is licensed for non-commercial research only.
Environment: NEWTON_PYTHON (the NeDO-Metal worker Python), NEWTON_ITERATIONS (default 10).
The add-on must be installed as the extension bl_ext.user_default.newton_blender.

The body is a mesh driven by a Mesh Cache (PC2) resampled from the sequence's 30 fps to the scene's 60 fps.
Each garment component becomes its own Cloth object at its recorded first-frame positions, which the add-on takes
as the rest shape. The add-on has no attachments, so the sequence's 8 attachment vertices are dropped; the garments
hang on the body by contact alone. The garments use NeDO-Metal's built-in material, not ballet.yaml's.
"""

import os
import pathlib
import struct
import sys
import time

import addon_utils
import bpy
import numpy as np

ADDON = "bl_ext.user_default.newton_blender"
REPO = pathlib.Path(__file__).resolve().parents[1]
FPS = 60
seq, out, *length = sys.argv[sys.argv.index("--") + 1 :]
seq, out = pathlib.Path(seq), pathlib.Path(out).resolve()

garment, body = np.load(seq / "garment.npz"), np.load(seq / "body.npz")
if "stitch_indices" in garment:
    raise SystemExit("this sequence has stitches, which the add-on doesn't support")


def to_blender(p):
    """NeDO Y-up (x, y, z) -> Blender Z-up (x, -z, y)."""
    return np.stack((p[..., 0], -p[..., 2], p[..., 1]), axis=-1)


# Resample the body to the scene rate. Scene frame 1 + f is sequence time f / FPS.
times = body["timestamps"]
seconds = float(length[0]) if length else float(times[-1])
frames = int(round(seconds * FPS))
t = np.arange(frames + 1) / FPS
i = np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 2)
w = ((t - times[i]) / (times[i + 1] - times[i]))[:, None, None].astype(np.float32)
body_verts = to_blender((1 - w) * body["vertices"][i] + w * body["vertices"][i + 1])
# Put the lowest foot of the whole sequence on z = 0, so a floor can sit there.
lift = np.array([0, 0, -to_blender(body["vertices"])[..., 2].min()], np.float32)
body_verts += lift
cloth_verts = to_blender(garment["cloth_positions"]) + lift

bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable(ADDON, default_set=True)
newton = sys.modules[ADDON]
scene = bpy.context.scene
settings = scene.newton
settings.solver, settings.device = "nedo", "metal"
p = bpy.context.preferences.addons[ADDON].preferences
p.repo_root = str(REPO)
setattr(p, f"python_{newton.backend(settings)}", os.environ["NEWTON_PYTHON"])
scene.frame_start, scene.frame_end, scene.render.fps = 1, 1 + frames, FPS


def material(name, rgb):
    m = bpy.data.materials.new(name)
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.8
    return m


def mesh_object(name, verts, tris, rgb):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts.tolist(), [], tris.tolist())
    mesh.shade_smooth()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(material(name, rgb))
    return obj


out.parent.mkdir(parents=True, exist_ok=True)
dancer = mesh_object("Dancer", body_verts[0], body["body_triangles"], (0.58, 0.55, 0.5))
pc2 = out.with_name(out.stem + "_dancer.pc2")
with open(pc2, "wb") as f:
    f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, body_verts.shape[1], 1.0, 1.0, body_verts.shape[0]))
    f.write(body_verts.astype("<f4").tobytes())
cache = dancer.modifiers.new("Motion", "MESH_CACHE")
cache.cache_format, cache.filepath, cache.frame_start = "PC2", str(pc2), 1.0
dancer.newton_role = "COLLIDER"

# One Cloth per garment component, with its triangles renumbered to the component's vertices.
components, tris = garment["component_id"], garment["triangles"]
colors = [(0.04, 0.2, 0.67), (0.69, 0.07, 0.04)]
for k in np.unique(components):
    ids = np.flatnonzero(components == k)
    local = np.full(len(components), -1)
    local[ids] = np.arange(len(ids))
    cloth = mesh_object(f"Garment{k}", cloth_verts[ids], local[tris[components[tris[:, 0]] == k]], colors[k % 2])
    cloth.newton_role = "CLOTH"

errors, warnings = newton.preflight(bpy.context)
print("PREFLIGHT", errors, warnings)
print("COLLIDER", newton.mesh_report(dancer, bpy.context.evaluated_depsgraph_get()))
if errors:
    raise SystemExit(errors[0])

settings.iterations = int(os.environ.get("NEWTON_ITERATIONS", "10"))
settings.cache_dir = str(out.parent / "newton_cache") + "/"
bpy.ops.wm.save_as_mainfile(filepath=str(out))
start = time.perf_counter()
result = bpy.ops.newton.bake(wait=True)
print(f"RESULT bake {result} {settings.status} in {time.perf_counter() - start:.1f} s ({frames} frames)")
bpy.ops.wm.save_mainfile()
