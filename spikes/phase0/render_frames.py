"""Render a few frames of a baked .blend to PNG to check the Mesh Cache playback.

Run: Blender -b out/vbd_drape.blend --python spikes/phase0/render_frames.py -- 1 30 121
"""

import pathlib
import sys

import bpy
from mathutils import Vector

frames = [int(f) for f in sys.argv[sys.argv.index("--") + 1 :]]
scene = bpy.context.scene
out = pathlib.Path(bpy.data.filepath).with_suffix("")

cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(cam)
cam.location = (1.6, -1.6, 1.0)
cam.rotation_euler = (Vector((0, 0, -0.1)) - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.rotation_euler = (0.6, 0.2, 0.8)
scene.collection.objects.link(sun)

scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.show_shadows = True
scene.render.resolution_x, scene.render.resolution_y = 480, 360
for f in frames:
    scene.frame_set(f)
    scene.render.filepath = f"{out}_f{f:03d}.png"
    bpy.ops.render.render(write_still=True)
    print("RESULT wrote", scene.render.filepath)
