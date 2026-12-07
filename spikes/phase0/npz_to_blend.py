"""Turn an npz of per-frame positions (positions [F,N,3], triangles [T,3]) into a .blend with a PC2 Mesh Cache.

Run: Blender -b --factory-startup --python spikes/phase0/npz_to_blend.py -- in.npz out.blend [fps]
"""

import pathlib
import struct
import sys

import bpy
import numpy as np

src, dst, *rest = sys.argv[sys.argv.index("--") + 1 :]
fps = int(rest[0]) if rest else 60
data = np.load(src)
frames, tris = data["positions"].astype("<f4"), data["triangles"].astype(np.int32)

bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("Cloth")
mesh.from_pydata(frames[0].tolist(), [], tris.tolist())
obj = bpy.data.objects.new("Cloth", mesh)
bpy.context.scene.collection.objects.link(obj)
for p in obj.data.polygons:
    p.use_smooth = True

pc2 = pathlib.Path(dst).resolve().with_suffix(".pc2")
with open(pc2, "wb") as f:
    f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, frames.shape[1], 1.0, 1.0, frames.shape[0]))
    f.write(frames.tobytes())
mod = obj.modifiers.new("NewtonCache", "MESH_CACHE")
mod.cache_format, mod.filepath, mod.frame_start = "PC2", str(pc2), 1.0
scene = bpy.context.scene
scene.frame_start, scene.frame_end, scene.render.fps = 1, frames.shape[0], fps
bpy.ops.wm.save_as_mainfile(filepath=str(pathlib.Path(dst).resolve()))
print("RESULT", dst, frames.shape, "finite", np.isfinite(frames).all())
