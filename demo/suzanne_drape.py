# SPDX-License-Identifier: GPL-3.0-or-later
"""Demo scene: three cloth layers drop onto Suzanne, who then turns her head.

Build and bake headless:
    Blender -b --factory-startup --python demo/suzanne_drape.py -- <solver> <device> <out.blend> [frames]
<solver> is nedo or newton_vbd. For nedo, device metal runs NeDO-Metal and cuda the official NeDO.
Optional environment: NEWTON_PYTHON (worker Python) and NEDO_ROOT (official NeDO checkout); by default the add-on
uses what the setup script made.
The add-on must be installed as the extension bl_ext.user_default.newton_blender.
"""

import math
import os
import pathlib
import sys

import addon_utils
import bpy

ADDON = "bl_ext.user_default.newton_blender"
REPO = pathlib.Path(__file__).resolve().parents[1]
solver, device, out, *rest = sys.argv[sys.argv.index("--") + 1 :]
frames = int(rest[0]) if rest else 240

bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable(ADDON, default_set=True)

scene = bpy.context.scene
settings = scene.newton
settings.solver, settings.device = solver, device
p = bpy.context.preferences.addons[ADDON].preferences
p.repo_root = str(REPO)
p.nedo_root = os.environ.get("NEDO_ROOT", "")
if "NEWTON_PYTHON" in os.environ:
    setattr(p, f"python_{sys.modules[ADDON].backend(settings)}", os.environ["NEWTON_PYTHON"])
scene.frame_start, scene.frame_end, scene.render.fps = 1, 1 + frames, 60


def material(name, rgb):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.8
    return m


bpy.ops.mesh.primitive_monkey_add(size=0.6, location=(0, 0, 0.32), rotation=(0, 0, 0))
head = bpy.context.active_object
head.name = "Suzanne"
head.modifiers.new("Subdivision", "SUBSURF").levels = 1
bpy.ops.object.shade_smooth()
head.data.materials.append(material("Clay", (0.75, 0.72, 0.68)))

turn_start = 1 + frames // 2
head.rotation_euler = (0, 0, 0)
head.keyframe_insert("rotation_euler", frame=turn_start)
head.rotation_euler = (0, 0, math.radians(75))
head.keyframe_insert("rotation_euler", frame=1 + frames)

bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -0.025), scale=(2.4, 2.4, 0.05))
ground = bpy.context.active_object
ground.name = "Ground"
ground.data.materials.append(material("Floor", (0.2, 0.2, 0.22)))
# Suzanne is open, so Make Collider gives her a hidden closed stand-in (Suzanne_collider). The ground box is closed.
with bpy.context.temp_override(selected_objects=[head, ground], active_object=head):
    bpy.ops.newton.make_collider()

colors = [(0.85, 0.25, 0.2), (0.95, 0.75, 0.3), (0.2, 0.45, 0.85)]
for k, rgb in enumerate(colors):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=41, y_subdivisions=41, size=1.0, location=(0, 0, 0.72 + 0.040 * k), rotation=(0, 0, math.radians(25 * k)))
    cloth = bpy.context.active_object
    cloth.name = f"Cloth{k}"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.ops.object.shade_smooth()
    cloth.modifiers.new("Solidify", "SOLIDIFY").thickness = 0.003
    cloth.data.materials.append(material(f"Fabric{k}", rgb))
    cloth.newton_role = "CLOTH"

cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(cam)
cam.location = (2.1, -2.3, 1.45)
cam.data.lens = 45
target = bpy.data.objects.new("CameraTarget", None)
target.location = (0, 0, 0.3)
scene.collection.objects.link(target)
cam.constraints.new("TRACK_TO").target = target
scene.camera = cam
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.data.energy = 3.0
sun.rotation_euler = (math.radians(40), math.radians(10), math.radians(30))
scene.collection.objects.link(sun)
world = bpy.data.worlds.new("World")
world.color = (0.05, 0.05, 0.06)
scene.world = world

settings.iterations = int(os.environ.get("NEWTON_ITERATIONS", "10"))
settings.cache_dir = str(pathlib.Path(out).resolve().parent / "newton_cache") + "/"
bpy.ops.wm.save_as_mainfile(filepath=str(pathlib.Path(out).resolve()))
result = bpy.ops.newton.bake(wait=True)
print("RESULT bake", result, settings.status)
bpy.ops.wm.save_mainfile()
