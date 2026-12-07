# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture the add-on in the real Blender UI as a PNG sequence, for the launch video.

Blender video/capture/start.blend --enable-event-simulate -p 0 0 1920 1080 --python video/footage/capture_ui.py -- <out_dir> [frames]

Opening a .blend skips the splash screen. --enable-event-simulate lets the script click the Newton sidebar tab, because
Blender 5.3 has no Python call that picks a sidebar tab.

A timer drives the same operators a user clicks (Add Cloth, Make Collider, Live) and screenshots the window after
each step. During Live it moves Suzanne a little every frame, the same code path as dragging her with G, and records
how long each simulated frame took, so the film can say how much it was sped up.
"""

import importlib
import json
import math
import os
import pathlib
import sys
import time

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
OUT = pathlib.Path(args[0]).resolve()
FRAMES = int(args[1]) if len(args) > 1 else 90
OUT.mkdir(parents=True, exist_ok=True)
nb = importlib.import_module("bl_ext.user_default.newton_blender")

shot = 0
TAB_INSET = int(args[2]) if len(args) > 2 else 24
NEWTON_TAB_FROM_TOP = int(args[3]) if len(args) > 3 else 150
log = {"steps": [], "frame_ms": []}


def ctx():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    return bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region)


def snap(label, repeat=1):
    global shot
    if repeat:
        with ctx():
            bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)
    for _ in range(repeat):
        with ctx():
            bpy.ops.screen.screenshot(filepath=str(OUT / f"{shot:04d}.png"), check_existing=False)
        log["steps"].append({"shot": shot, "label": label})
        shot += 1


def select_only(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def show_only_newton_tab():
    """Blender 5.3 has no way to pick a sidebar tab from Python, so for the capture only, the other sidebar tabs'
    panels are unregistered and the Newton tab is the one left. The Newton panel itself is untouched."""
    for cls in list(bpy.types.Panel.__subclasses__()):
        if getattr(cls, "bl_space_type", "") == "VIEW_3D" and getattr(cls, "bl_region_type", "") == "UI" and getattr(cls, "bl_category", "") != "Newton":
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass


def ui_region():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
    return window, next(r for r in area.regions if r.type == "UI")


def click(x, y):
    window, _ = ui_region()
    window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y)
    window.event_simulate(type="LEFTMOUSE", value="PRESS", x=x, y=y)
    window.event_simulate(type="LEFTMOUSE", value="RELEASE", x=x, y=y)


def setup():
    with ctx():
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.frame_current = 1, 1 + FRAMES, 1
    scene.render.fps = 60
    with ctx():
        bpy.ops.mesh.primitive_monkey_add(size=0.6, location=(0, 0, 0.32))
        bpy.ops.object.shade_smooth()
    suzanne = bpy.context.active_object
    suzanne.name = "Suzanne"
    suzanne.color = (0.79, 0.76, 0.72, 1.0)
    with ctx():
        bpy.ops.mesh.primitive_plane_add(size=3)
    floor = bpy.context.active_object
    floor.name = "Floor"
    floor.color = (0.32, 0.33, 0.35, 1.0)
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.show_region_ui = False
                space.shading.type = "SOLID"
                space.shading.color_type = "OBJECT"
                space.overlay.show_floor = True
                r3d = space.region_3d
                target, eye = Vector((0, 0, 0.35)), Vector((1.7, -2.0, 1.25))
                r3d.view_location = target
                r3d.view_distance = (eye - target).length
                r3d.view_rotation = (eye - target).to_track_quat("Z", "Y")
    # A saved file makes the cache folder (//newton_cache/) resolve instead of showing red.
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT.parent / f"{OUT.name}_scene.blend"))
    scene.newton.solver = "nedo"
    scene.newton.device = "metal" if sys.platform == "darwin" else "cuda"
    return suzanne, floor


def properties(tab):
    """Switch the Properties editor to a tab (PHYSICS, SCENE...), which Python can do, unlike sidebar tabs."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "PROPERTIES":
                area.spaces.active.context = tab


def steps():
    suzanne, floor = setup()
    yield "scene", 15
    with ctx():
        bpy.ops.newton.add_cloth()
    bpy.context.active_object.color = (0.23, 0.48, 0.84, 1.0)
    properties("PHYSICS")
    yield "add_cloth_physics_tab", 20
    select_only(suzanne)
    with ctx():
        bpy.ops.newton.make_collider()
    select_only(bpy.data.objects[f"{suzanne.name}_collider"])
    properties("PHYSICS")
    yield "make_collider_suzanne", 15
    select_only(floor)
    with ctx():
        bpy.ops.newton.make_collider()
    select_only(suzanne)
    properties("SCENE")
    yield "newton_world", 20
    with ctx():
        bpy.ops.newton.live()
    yield "live_started", 10
    scene = bpy.context.scene
    x0 = suzanne.location.x
    for f in range(scene.frame_start + 1, scene.frame_start + FRAMES + 1):
        if f > scene.frame_start + 30:
            suzanne.location.x = x0 + 0.35 * math.sin((f - scene.frame_start - 30) / 30.0 * math.pi)
        started = time.perf_counter()
        scene.frame_set(f)
        log["frame_ms"].append((time.perf_counter() - started) * 1e3)
        yield f"live_frame_{f}", 1
    with ctx():
        bpy.ops.newton.live(stop=True)
    yield "live_stopped", 15


runner = steps()


def tick():
    try:
        label, repeat = next(runner)
    except StopIteration:
        ms = sorted(log["frame_ms"])
        log["frame_ms_median"] = ms[len(ms) // 2] if ms else None
        log["platform"] = sys.platform
        (OUT / "capture.json").write_text(json.dumps(log, indent=2))
        print("RESULT captured", shot, "shots, median frame ms", log["frame_ms_median"])
        os._exit(0)
    snap(label, repeat)
    # Return to Blender's event loop between steps so simulated clicks and redraws are processed.
    return 0.5 if repeat == 0 else 0.1


bpy.app.timers.register(tick, first_interval=3.0)
