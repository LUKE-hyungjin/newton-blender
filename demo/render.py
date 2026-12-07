# SPDX-License-Identifier: GPL-3.0-or-later
"""Render a baked demo .blend with EEVEE.

Blender -b <file.blend> --python demo/render.py -- stills <frame> [<frame> ...]
Blender -b <file.blend> --python demo/render.py -- video <out.mp4> [resolution_percentage]
"""

import pathlib
import sys

import bpy

mode, *args = sys.argv[sys.argv.index("--") + 1 :]
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 1280, 720
base = pathlib.Path(bpy.data.filepath).with_suffix("")

if mode == "stills":
    scene.render.resolution_percentage = 50
    for f in map(int, args):
        scene.frame_set(f)
        scene.render.filepath = f"{base}_f{f:03d}.png"
        bpy.ops.render.render(write_still=True)
        print("RESULT wrote", scene.render.filepath)
else:
    scene.render.resolution_percentage = int(args[1]) if len(args) > 1 else 100
    scene.render.image_settings.media_type = "VIDEO"
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "HIGH"
    scene.render.filepath = str(pathlib.Path(args[0]).resolve())
    bpy.ops.render.render(animation=True)
    print("RESULT wrote", scene.render.filepath)
