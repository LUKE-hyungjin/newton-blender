# SPDX-License-Identifier: Apache-2.0
"""Newton SolverVBD backend. Colliders are triangle-mesh particles driven kinematically every substep."""

from __future__ import annotations

import numpy as np
import warp as wp

import newton

WARP_DEVICES = {"cpu": "cpu", "metal": "metal:0", "cuda": "cuda:0"}


def run(job, progress) -> list[np.ndarray]:
    s = job.settings
    device = WARP_DEVICES[s.device]
    builder = newton.ModelBuilder(gravity=wp.vec3(*s.gravity))

    cloth_ranges = []
    for cloth in job.cloths:
        start = builder.particle_count
        builder.add_cloth_mesh(
            pos=wp.vec3(0.0, 0.0, 0.0),
            rot=wp.quat_identity(),
            scale=1.0,
            vel=wp.vec3(0.0, 0.0, 0.0),
            vertices=[wp.vec3(*v) for v in cloth.verts],
            indices=cloth.tris.flatten().tolist(),
            density=0.2,
            tri_ke=1.0e3,
            tri_ka=1.0e3,
            tri_kd=1.0e-4,
            edge_ke=1.0e-2,
            edge_kd=1.0e-5,
            particle_radius=0.005,
        )
        for p in cloth.pinned:
            builder.particle_mass[start + int(p)] = 0.0
            builder.particle_flags[start + int(p)] &= ~int(newton.ParticleFlags.ACTIVE)
        cloth_ranges.append((start, builder.particle_count))

    collider_ranges = []
    for collider in job.colliders:
        start = builder.particle_count
        builder.add_cloth_mesh(
            pos=wp.vec3(0.0, 0.0, 0.0),
            rot=wp.quat_identity(),
            scale=1.0,
            vel=wp.vec3(0.0, 0.0, 0.0),
            vertices=[wp.vec3(*v) for v in collider.verts[0]],
            indices=collider.tris.flatten().tolist(),
            density=0.0,
            tri_ke=0.0,
            tri_ka=0.0,
            edge_ke=0.0,
            particle_radius=0.005,
        )
        for p in range(start, builder.particle_count):
            builder.particle_mass[p] = 0.0
            builder.particle_flags[p] &= ~int(newton.ParticleFlags.ACTIVE)
        collider_ranges.append((start, builder.particle_count))

    builder.color(include_bending=True)
    model = builder.finalize(device=device)
    model.soft_contact_ke = 1.0e3
    model.soft_contact_kd = 1.0e-2
    model.soft_contact_mu = 0.5

    solver = newton.solvers.SolverVBD(
        model,
        iterations=s.iterations,
        particle_enable_self_contact=True,
        particle_self_contact_margin=0.004,
        particle_self_contact_gap=0.004,
    )
    state_0, state_1 = model.state(), model.state()
    control = model.control()
    dt = 1.0 / (s.fps * s.substeps)

    q = state_0.particle_q.numpy()
    frames = [[q[a:b].copy()] for a, b in cloth_ranges]
    for frame in range(1, s.frames + 1):
        for sub in range(1, s.substeps + 1):
            if collider_ranges:
                w = sub / s.substeps
                q = state_0.particle_q.numpy()
                qd = state_0.particle_qd.numpy()
                for (a, b), collider in zip(collider_ranges, job.colliders):
                    target = (1.0 - w) * collider.verts[frame - 1] + w * collider.verts[frame]
                    qd[a:b] = (target - q[a:b]) / dt
                    q[a:b] = target
                state_0.particle_q.assign(q)
                state_0.particle_qd.assign(qd)
            state_0.clear_forces()
            solver.step(state_0, state_1, control, None, dt)
            state_0, state_1 = state_1, state_0
        q = state_0.particle_q.numpy()
        for out, (a, b) in zip(frames, cloth_ranges):
            out.append(q[a:b].copy())
        progress(frame)
    return [np.stack(f) for f in frames]
