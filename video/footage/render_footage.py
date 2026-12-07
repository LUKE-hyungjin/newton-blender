# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the launch video's simulation footage from baked results. Nothing here simulates; every frame is a saved bake.

From the repository root, with any Python 3:

    python3 video/footage/render_footage.py                 # every clip, then MP4s and stills
    python3 video/footage/render_footage.py b_nedo hero_nedo  # some clips

Each clip renders PNGs into out/video_footage/<clip>/ (existing PNGs are kept, delete the folder to redo one), then
ffmpeg encodes video/assets/footage/<clip>.mp4 at 30 fps and copies the clip's still to <clip>.png.

Inside Blender (the driver runs this):

    Blender -b --factory-startup --python render_footage.py -- <clip> [clip_frame,...]

Frame mapping: clip frame k shows scene frame 1 + 2k, which is bake result index 2k (index 0 is the rest pose).
The sims run at 60 fps, so every 2nd frame at 30 fps plays in real time.
"""

import math
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
BLENDER = "/Applications/Blender-5.3.app/Contents/MacOS/Blender"
FFMPEG = "/opt/homebrew/bin/ffmpeg"
FRAMES_DIR = ROOT / "out/video_footage"
DELIVER_DIR = ROOT / "video/assets/footage"

# clip -> (source, number of clip frames, clip frame for the still)
CLIPS = {
    "b_blender_default": ("B/blender_q5", 91, 48),
    "b_blender_q10": ("B/blender_q10", 91, 90),
    "b_nedo": ("B/nedo_metal", 91, 90),
    "hero_nedo": ("hero", 121, 120),
    "dance_nedo": ("dance", 135, 30),
}

FLOOR, BACKGROUND, CLAY = "#3a3d42", "#24272b", "#c9c3b8"
FABRIC = ["#d9483b", "#f2b544", "#3a7bd5"]
SOLIDIFY_M = 0.0025
WORLD_FILL = 0.12
TARGET = (0.0, 0.0, 0.32)
# The camera of scene.py's build(): azimuth of (2.1, -2.3), 20 degrees above the target.
CAM_AZIMUTH = math.degrees(math.atan2(-2.3, 2.1))
CAM_ELEVATION, CAM_DISTANCE, CAM_LENS = 20.0, 3.3, 50.0
HERO_DISTANCE, HERO_ORBIT = (3.6, 2.75), (-10.0, 10.0)
# NeDO's ballet example (demo/nedo_ballet.py): clip frame k shows scene frame DANCE_START + 2k, sim time 2.5 s on.
DANCE_START, DANCE_AZIMUTH, DANCE_ORBIT = 151, -30.0, (-7.5, 7.5)
DANCE_ELEVATION, DANCE_DISTANCE, DANCE_AIM = 6.0, 5.8, 0.95


def linear(hex_color):
    """sRGB hex to linear RGBA, which is what Blender's colour sockets take."""
    srgb = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb) + (1.0,)


def orbit(azimuth, elevation, distance):
    a, e = math.radians(azimuth), math.radians(elevation)
    return (
        TARGET[0] + distance * math.cos(e) * math.cos(a),
        TARGET[1] + distance * math.cos(e) * math.sin(a),
        TARGET[2] + distance * math.sin(e),
    )


# ---------------------------------------------------------------- inside Blender


def principled(name, color, roughness, sheen=0.0):
    import bpy

    mat = bpy.data.materials.new(name)
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = linear(color)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Specular IOR Level"].default_value = 0.3
    bsdf.inputs["Sheen Weight"].default_value = sheen
    return mat


def floor_material():
    """Lit floor near the subject, fading into the flat background colour with distance, so there is no horizon."""
    import bpy

    mat = principled("StudioFloor", FLOOR, 0.9)
    mat.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.05
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf, out = nodes["Principled BSDF"], nodes["Material Output"]
    emit = nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = linear(BACKGROUND)
    geo = nodes.new("ShaderNodeNewGeometry")
    flat = nodes.new("ShaderNodeVectorMath")
    flat.operation = "MULTIPLY"
    flat.inputs[1].default_value = (1, 1, 0)
    length = nodes.new("ShaderNodeVectorMath")
    length.operation = "LENGTH"
    ramp = nodes.new("ShaderNodeMapRange")
    ramp.interpolation_type = "SMOOTHERSTEP"
    ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = 1.6, 6.0
    mix = nodes.new("ShaderNodeMixShader")
    links.new(geo.outputs["Position"], flat.inputs[0])
    links.new(flat.outputs["Vector"], length.inputs[0])
    links.new(length.outputs["Value"], ramp.inputs["Value"])
    links.new(ramp.outputs["Result"], mix.inputs["Fac"])
    links.new(bsdf.outputs["BSDF"], mix.inputs[1])
    links.new(emit.outputs["Emission"], mix.inputs[2])
    links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def area_light(name, color, watts, size, azimuth, elevation, distance):
    import bpy

    light = bpy.data.lights.new(name, "AREA")
    light.energy, light.size, light.color = watts, size, color
    light.use_shadow = True
    light.use_shadow_jitter = True
    obj = bpy.data.objects.new(name, light)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = orbit(azimuth, elevation, distance)
    aim = obj.constraints.new("TRACK_TO")
    aim.target = bpy.data.objects["StudioTarget"]
    return obj


def studio(suzanne, sheets, hide, floor_z, fabric=FABRIC):
    """The one look every clip shares: render settings, world, floor, lights, materials, camera."""
    import bpy

    scene = bpy.context.scene
    r = scene.render
    r.engine = "BLENDER_EEVEE"
    r.resolution_x, r.resolution_y, r.resolution_percentage = 1920, 1080, 100
    r.fps, r.use_motion_blur, r.film_transparent, r.use_stamp = 30, False, False, False
    r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGB"
    scene.view_settings.view_transform, scene.view_settings.look = "Standard", "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0.0, 1.0
    e = scene.eevee
    e.taa_render_samples = 64
    e.use_shadows, e.shadow_ray_count, e.shadow_step_count = True, 2, 8
    e.use_raytracing, e.ray_tracing_method = True, "SCREEN"
    e.use_fast_gi, e.fast_gi_distance = True, 0.4

    # The camera sees the background colour; everything else gets a brighter neutral fill from the world.
    world = bpy.data.worlds.new("Studio")
    nodes, links = world.node_tree.nodes, world.node_tree.links
    seen = nodes["Background"]
    seen.inputs["Color"].default_value = linear(BACKGROUND)
    fill = nodes.new("ShaderNodeBackground")
    fill.inputs["Color"].default_value, fill.inputs["Strength"].default_value = (0.9, 0.92, 0.95, 1), WORLD_FILL
    path, mix = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    links.new(fill.outputs["Background"], mix.inputs[1])
    links.new(seen.outputs["Background"], mix.inputs[2])
    links.new(mix.outputs["Shader"], nodes["World Output"].inputs["Surface"])
    scene.world = world

    for obj in hide:
        obj.hide_render = True
    for obj in list(scene.objects):
        if obj.type == "LIGHT":
            obj.hide_render = True
    bpy.ops.mesh.primitive_plane_add(size=60.0, location=(0, 0, floor_z))
    floor = bpy.context.active_object
    floor.name = "StudioFloor"
    floor.data.materials.append(floor_material())

    target = bpy.data.objects.new("StudioTarget", None)
    target.location = TARGET
    scene.collection.objects.link(target)
    # Warm key from the camera's upper left, cool rim from behind and to the right.
    area_light("Key", (1.0, 0.86, 0.72), 160, 2.5, CAM_AZIMUTH - 60, 40, 4.0)
    area_light("Rim", (0.62, 0.76, 1.0), 260, 1.5, CAM_AZIMUTH + 155, 40, 3.5)

    # Render Suzanne at the subdivision level the solvers saw.
    for m in suzanne.modifiers:
        if m.type == "SUBSURF":
            m.render_levels = m.levels
    suzanne.data.materials.clear()
    suzanne.data.materials.append(principled("Clay", CLAY, 0.8))
    for sheet, color in zip(sheets, fabric):
        sheet.data.materials.clear()
        sheet.data.materials.append(principled(f"Fabric_{sheet.name}", color, 0.85, sheen=0.2))
        solid = next((m for m in sheet.modifiers if m.type == "SOLIDIFY"), None) or sheet.modifiers.new("Solidify", "SOLIDIFY")
        solid.thickness, solid.offset, solid.show_viewport = SOLIDIFY_M, 0.0, False

    cam = bpy.data.objects.new("StudioCamera", bpy.data.cameras.new("StudioCamera"))
    scene.collection.objects.link(cam)
    cam.data.lens, cam.data.sensor_fit, cam.data.dof.use_dof = CAM_LENS, "AUTO", False
    cam.constraints.new("TRACK_TO").target = target
    cam.location = orbit(CAM_AZIMUTH, CAM_ELEVATION, CAM_DISTANCE)
    scene.camera = cam
    return cam


def load_scene_module():
    """scene.py calls main() at import; run its source without that last call."""
    source = (ROOT / "bench/compare_blender_cloth/scene.py").read_text()
    head, tail = source.rstrip().rsplit("\n", 1)
    assert tail.strip() == "main()", tail
    namespace = {"__name__": "compare_scene"}
    exec(compile(head, "scene.py", "exec"), namespace)
    return namespace


def frame_renderer(clip):
    """Build the clip's scene and return show(k), which poses clip frame k."""
    import json

    import bpy
    import numpy as np

    source = CLIPS[clip][0]
    if source == "hero":
        bpy.ops.wm.open_mainfile(filepath=str(ROOT / "out/demo/nedo_metal.blend"))
        scene = bpy.context.scene
        objs = scene.objects
        sheets = [objs[f"Cloth{i}"] for i in range(3)]
        # The add-on is not loaded here, so its collider role is unreadable: name the collider objects instead.
        hide = [objs["Suzanne_collider"], objs["Ground"]]
        cam = studio(objs["Suzanne"], sheets, hide, floor_z=0.0)
        n = CLIPS[clip][1]

        def show(k):
            t = k / (n - 1)
            cam.location = orbit(
                CAM_AZIMUTH + HERO_ORBIT[0] + t * (HERO_ORBIT[1] - HERO_ORBIT[0]),
                CAM_ELEVATION,
                HERO_DISTANCE[0] + t * (HERO_DISTANCE[1] - HERO_DISTANCE[0]),
            )
            scene.frame_set(1 + 2 * k)

        return show

    if source == "dance":
        return dance_renderer(CLIPS[clip][1])

    scene_name, contender = source.split("/")
    mod = load_scene_module()
    sheets, (suzanne, floor) = mod["build"](scene_name)
    scene = bpy.context.scene
    for o in [o for o in scene.objects if o.type == "CAMERA" or o.name == "CameraTarget"]:
        bpy.data.objects.remove(o)
    studio(suzanne, sheets, [floor], floor_z=0.0)
    run_dir = ROOT / "out/compare_blender_cloth" / scene_name / contender / "warm1"
    job_dir = run_dir / json.loads((run_dir / "run.json").read_text())["job_dir"]
    results = [np.load(job_dir / f"result_{i}.npy") for i in range(len(sheets))]
    for sheet, positions in zip(sheets, results):
        assert sheet.matrix_world.is_identity and positions.shape[1] == len(sheet.data.vertices), sheet.name

    def show(k):
        scene.frame_set(1 + 2 * k)
        for sheet, positions in zip(sheets, results):
            sheet.data.vertices.foreach_set("co", positions[2 * k].ravel())
            sheet.data.update()

    return show


def dance_renderer(n):
    """The dancer travels about 1.5 m in the clip, so the camera and lights follow her smoothed centre."""
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector

    bpy.ops.wm.open_mainfile(filepath=str(ROOT / "out/demo/nedo_ballet.blend"))
    scene = bpy.context.scene
    dancer, garments = scene.objects["Dancer"], [scene.objects["Garment0"], scene.objects["Garment1"]]
    centers, feet = [], []
    for k in range(n):
        scene.frame_set(DANCE_START + 2 * k)
        mesh = dancer.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        co = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        centers.append(co.mean(0))
        feet.append(co[:, 2].min())
    # Render-only: move the dance to the origin, where the floor's fade is centred. Both meshes are Mesh Caches in
    # object space, so moving the objects moves the baked surfaces rigidly.
    centers = np.array(centers)
    shift = -centers[:, :2].mean(0)
    for obj in [dancer, *garments]:
        obj.location = (*shift, 0.0)
    half = 15
    padded = np.pad(centers[:, :2], ((half, half), (0, 0)), mode="edge")
    path = np.stack([padded[k : k + 2 * half + 1].mean(0) for k in range(n)]) + shift
    floor_z = float(min(feet))
    cam = studio(dancer, garments, [], floor_z, fabric=[FABRIC[2], FABRIC[0]])
    target = scene.objects["StudioTarget"]
    turn = Matrix.Rotation(math.radians(DANCE_AZIMUTH - CAM_AZIMUTH), 3, "Z")
    lights = [(scene.objects[name], turn @ (scene.objects[name].location - Vector(TARGET))) for name in ("Key", "Rim")]

    def show(k):
        t = k / (n - 1)
        target.location = (*path[k], floor_z + DANCE_AIM)
        for light, offset in lights:
            light.location = target.location + offset
        azimuth = DANCE_AZIMUTH + DANCE_ORBIT[0] + t * (DANCE_ORBIT[1] - DANCE_ORBIT[0])
        cam.location = target.location + Vector(orbit(azimuth, DANCE_ELEVATION, DANCE_DISTANCE)) - Vector(TARGET)
        scene.frame_set(DANCE_START + 2 * k)

    return show


def render_in_blender(clip, only):
    import bpy

    # A frame list is a look test: it renders into test/ and always overwrites.
    out = FRAMES_DIR / "test" / clip if only else FRAMES_DIR / clip
    out.mkdir(parents=True, exist_ok=True)
    show = frame_renderer(clip)
    for k in only or range(CLIPS[clip][1]):
        path = out / f"{k:04d}.png"
        if path.exists() and not only:
            continue
        show(k)
        bpy.context.scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
    print("RENDERED", clip)


# ---------------------------------------------------------------- driver


def drive(clips):
    DELIVER_DIR.mkdir(parents=True, exist_ok=True)
    procs = {c: subprocess.Popen([BLENDER, "-b", "--factory-startup", "--python", __file__, "--", c], stdout=subprocess.DEVNULL) for c in clips}
    for clip, proc in procs.items():
        if proc.wait() != 0:
            raise SystemExit(f"{clip}: Blender exited {proc.returncode}")
        frames, still = FRAMES_DIR / clip, CLIPS[clip][2]
        assert len(list(frames.glob("*.png"))) == CLIPS[clip][1], clip
        mp4 = DELIVER_DIR / f"{clip}.mp4"
        subprocess.run(
            [FFMPEG, "-y", "-loglevel", "error", "-framerate", "30", "-i", str(frames / "%04d.png"),
             "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)],
            check=True,
        )
        shutil.copyfile(frames / f"{still:04d}.png", DELIVER_DIR / f"{clip}.png")
        print("wrote", mp4)


if __name__ == "__main__":
    if "--" in sys.argv:
        clip, *rest = sys.argv[sys.argv.index("--") + 1 :]
        render_in_blender(clip, [int(k) for k in rest[0].split(",")] if rest else None)
    else:
        drive(sys.argv[1:] or list(CLIPS))
