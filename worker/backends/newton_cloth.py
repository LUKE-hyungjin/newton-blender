# SPDX-License-Identifier: Apache-2.0
"""Newton cloth backends: SolverVBD and SolverXPBD on CPU, Metal (warp-metal) or CUDA.

Colliders are kinematic: their vertices are particles with zero mass that the worker moves every substep. VBD also
gets the collider triangles, so cloth collides against faces. XPBD collides particle against particle, so collider
particles get a radius that covers their spacing.
"""

from __future__ import annotations

import numpy as np
import warp as wp

import newton

WARP_DEVICES = {"cpu": "cpu", "metal": "metal:0", "cuda": "cuda:0"}

# Cloth parameters per solver. XPBD's spring correction is not averaged over neighbours, so it diverges at a real
# cloth density (0.2 kg/m^2); it uses the mass scale of Newton's own XPBD cloth example instead.
VBD_CLOTH = {"density": 0.2, "tri_ke": 1.0e3, "tri_ka": 1.0e3, "tri_kd": 1.0e-4, "edge_ke": 1.0e-2, "edge_kd": 1.0e-5}
XPBD_CLOTH = {"density": 200.0, "tri_ke": 0.0, "tri_ka": 0.0, "edge_ke": 1.0e1, "add_springs": True, "spring_ke": 1.0e3, "spring_kd": 1.0e0}


def mean_edge(verts: np.ndarray, tris: np.ndarray) -> float:
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    return float(np.linalg.norm(verts[e[:, 0]] - verts[e[:, 1]], axis=1).mean())


class Stepper:
    def __init__(self, job):
        s = job.settings
        self.kind = {"newton_vbd": "vbd", "newton_xpbd": "xpbd"}[s.solver]
        self.substeps, self.dt = s.substeps, 1.0 / (s.fps * s.substeps)
        builder = newton.ModelBuilder(gravity=wp.vec3(*s.gravity))
        params = VBD_CLOTH if self.kind == "vbd" else XPBD_CLOTH

        self.cloth_ranges = []
        for cloth in job.cloths:
            start = builder.particle_count
            radius = 0.4 * mean_edge(cloth.verts, cloth.tris)
            builder.add_cloth_mesh(
                pos=wp.vec3(0.0, 0.0, 0.0),
                rot=wp.quat_identity(),
                scale=1.0,
                vel=wp.vec3(0.0, 0.0, 0.0),
                vertices=[wp.vec3(*v) for v in cloth.verts],
                indices=cloth.tris.flatten().tolist(),
                particle_radius=radius,
                **params,
            )
            for p in cloth.pinned:
                self.make_kinematic(builder, start + int(p))
            self.cloth_ranges.append((start, builder.particle_count))

        self.collider_ranges = []
        for collider in job.colliders:
            start = builder.particle_count
            verts = collider.verts[0]
            if self.kind == "vbd":
                builder.add_cloth_mesh(
                    pos=wp.vec3(0.0, 0.0, 0.0),
                    rot=wp.quat_identity(),
                    scale=1.0,
                    vel=wp.vec3(0.0, 0.0, 0.0),
                    vertices=[wp.vec3(*v) for v in verts],
                    indices=collider.tris.flatten().tolist(),
                    density=0.0,
                    tri_ke=0.0,
                    tri_ka=0.0,
                    edge_ke=0.0,
                    particle_radius=0.005,
                )
            else:
                radius = 0.6 * mean_edge(verts, collider.tris)
                for v in verts:
                    builder.add_particle(wp.vec3(*v), wp.vec3(0.0, 0.0, 0.0), mass=0.0, radius=radius)
            for p in range(start, builder.particle_count):
                # XPBD only collides active particles, so its collider particles stay active with zero mass.
                if self.kind == "vbd":
                    self.make_kinematic(builder, p)
                else:
                    builder.particle_mass[p] = 0.0
            self.collider_ranges.append((start, builder.particle_count))

        if self.kind == "vbd":
            builder.color(include_bending=True)
        self.model = builder.finalize(device=WARP_DEVICES[s.device])
        self.model.soft_contact_ke = 1.0e3
        self.model.soft_contact_kd = 1.0e-2
        self.model.soft_contact_mu = 0.5
        self.model.particle_mu = 0.5
        if self.kind == "vbd":
            self.solver = newton.solvers.SolverVBD(
                self.model,
                iterations=s.iterations,
                particle_enable_self_contact=s.self_contact,
                particle_self_contact_margin=0.004,
                particle_self_contact_gap=0.004,
            )
        else:
            self.solver = newton.solvers.SolverXPBD(self.model, iterations=s.iterations)
        self.control = self.model.control()
        self.reset()

    @staticmethod
    def make_kinematic(builder, index: int) -> None:
        builder.particle_mass[index] = 0.0
        builder.particle_flags[index] &= ~int(newton.ParticleFlags.ACTIVE)

    def reset(self) -> None:
        self.state_0, self.state_1 = self.model.state(), self.model.state()

    def step(self, body_start: np.ndarray, body_end: np.ndarray) -> list[np.ndarray]:
        """Advance one frame. Bodies are all collider vertices concatenated, in Blender space."""
        for sub in range(1, self.substeps + 1):
            if self.collider_ranges:
                w = sub / self.substeps
                target = ((1.0 - w) * body_start + w * body_end).astype(np.float32)
                q = self.state_0.particle_q.numpy()
                qd = self.state_0.particle_qd.numpy()
                offset = 0
                for a, b in self.collider_ranges:
                    n = b - a
                    qd[a:b] = (target[offset : offset + n] - q[a:b]) / self.dt
                    q[a:b] = target[offset : offset + n]
                    offset += n
                self.state_0.particle_q.assign(q)
                self.state_0.particle_qd.assign(qd)
            self.state_0.clear_forces()
            self.solver.step(self.state_0, self.state_1, self.control, None, self.dt)
            self.state_0, self.state_1 = self.state_1, self.state_0
        cloths = self.cloths()
        if not all(np.isfinite(c).all() for c in cloths):
            raise FloatingPointError("nonfinite cloth state")
        return cloths

    def cloths(self) -> list[np.ndarray]:
        q = self.state_0.particle_q.numpy()
        return [q[a:b].copy() for a, b in self.cloth_ranges]

    def close(self) -> None:
        pass


def run(job, progress) -> list[np.ndarray]:
    stepper = Stepper(job)
    frames = [stepper.cloths()]
    for frame in range(1, job.settings.frames + 1):
        start = np.concatenate([c.verts[frame - 1] for c in job.colliders]) if job.colliders else np.zeros((0, 3), np.float32)
        end = np.concatenate([c.verts[frame] for c in job.colliders]) if job.colliders else start
        frames.append(stepper.step(start, end))
        progress(frame)
    return [np.stack([f[i] for f in frames]) for i in range(len(job.cloths))]
