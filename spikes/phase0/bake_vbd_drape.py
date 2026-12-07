"""Phase 0 spike: simulate a Blender-made cloth with Newton SolverVBD and bake it back as a PC2 cache.

Run: Blender -b --factory-startup --python spikes/phase0/bake_vbd_drape.py
"""

import pathlib
import struct
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / ".blender_site"))

import bpy
import numpy as np
import warp as wp

import newton

OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
FPS = 60
FRAMES = 120
SUBSTEPS = 10
ITERATIONS = 10
GRID_VERTS = 48
SPHERE_RADIUS = 0.3


def build_blender_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=GRID_VERTS, y_subdivisions=GRID_VERTS, size=1.2, location=(0, 0, 0.6))
    cloth = bpy.context.active_object
    cloth.name = "Cloth"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=SPHERE_RADIUS * 0.98, location=(0, 0, 0), segments=48, ring_count=24)
    bpy.ops.object.shade_smooth()
    bpy.ops.mesh.primitive_plane_add(size=4, location=(0, 0, -SPHERE_RADIUS))
    return cloth


def blender_triangles(obj):
    mesh = obj.data
    mesh.calc_loop_triangles()
    verts = np.array([v.co[:] for v in mesh.vertices], dtype=np.float32)
    tris = np.array([t.vertices[:] for t in mesh.loop_triangles], dtype=np.int32)
    return verts, tris


def build_newton_model(verts, tris):
    builder = newton.ModelBuilder()
    builder.add_ground_plane(height=-SPHERE_RADIUS)
    builder.add_shape_sphere(body=-1, radius=SPHERE_RADIUS)
    builder.add_cloth_mesh(
        pos=wp.vec3(0.0, 0.0, 0.0),
        rot=wp.quat_identity(),
        scale=1.0,
        vel=wp.vec3(0.0, 0.0, 0.0),
        vertices=[wp.vec3(*v) for v in verts],
        indices=tris.flatten().tolist(),
        density=0.2,
        tri_ke=1.0e3,
        tri_ka=1.0e3,
        tri_kd=1.0e-4,
        edge_ke=1.0e-3,
        edge_kd=1.0e-5,
        particle_radius=0.008,
    )
    builder.color(include_bending=True)
    model = builder.finalize(device="cpu")
    model.soft_contact_ke = 1.0e3
    model.soft_contact_kd = 1.0e-2
    model.soft_contact_mu = 0.5
    return model


def simulate(model):
    solver = newton.solvers.SolverVBD(model=model, iterations=ITERATIONS)
    state_0, state_1 = model.state(), model.state()
    control = model.control()
    pipeline = newton.CollisionPipeline(model)
    contacts = pipeline.contacts()
    dt = 1.0 / FPS / SUBSTEPS
    frames = [state_0.particle_q.numpy().copy()]
    frame_ms = []
    for _ in range(FRAMES):
        t = time.perf_counter()
        for _ in range(SUBSTEPS):
            state_0.clear_forces()
            pipeline.collide(state_0, contacts)
            solver.step(state_0, state_1, control, contacts, dt)
            state_0, state_1 = state_1, state_0
        q = state_0.particle_q.numpy()
        frame_ms.append((time.perf_counter() - t) * 1e3)
        frames.append(q.copy())
    return np.stack(frames), np.array(frame_ms)


def write_pc2(path, frames):
    n_frames, n_points, _ = frames.shape
    with open(path, "wb") as f:
        f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, n_points, 1.0, 1.0, n_frames))
        f.write(frames.astype("<f4").tobytes())


def attach_cache(obj, path, n_frames):
    mod = obj.modifiers.new("NewtonCache", "MESH_CACHE")
    mod.cache_format = "PC2"
    mod.filepath = str(path)
    mod.frame_start = 1.0
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, n_frames
    scene.render.fps = FPS


def main():
    cloth = build_blender_scene()
    verts, tris = blender_triangles(cloth)
    model = build_newton_model(verts, tris)
    frames, frame_ms = simulate(model)
    pc2 = OUT / "vbd_drape.pc2"
    write_pc2(pc2, frames)
    np.savez(OUT / "vbd_drape.npz", positions=frames.astype(np.float32), triangles=tris)
    attach_cache(cloth, pc2, len(frames))
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "vbd_drape.blend"))

    final = frames[-1]
    dist = np.linalg.norm(final, axis=1)
    warm = frame_ms[5:]
    print(f"RESULT verts {len(verts)} tris {len(tris)} frames {FRAMES} substeps {SUBSTEPS} iterations {ITERATIONS}")
    print(f"RESULT first_frame_ms {frame_ms[0]:.0f} warm_frame_ms median {np.median(warm):.1f} min {warm.min():.1f} max {warm.max():.1f} n {len(warm)}")
    print(f"RESULT finite {np.isfinite(frames).all()} min_z {final[:, 2].min():.4f} min_dist_to_sphere_center {dist.min():.4f} (radius {SPHERE_RADIUS})")
    print(f"RESULT max_edge_stretch {max_edge_stretch(frames[0], final, tris):.3f}")


def max_edge_stretch(rest, cur, tris):
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
    l1 = np.linalg.norm(cur[e[:, 0]] - cur[e[:, 1]], axis=1)
    return float((l1 / l0).max())


main()
