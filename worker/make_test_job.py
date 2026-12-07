# SPDX-License-Identifier: Apache-2.0
"""Write a small test job without Blender: stacked square sheets dropping onto a sphere that slides sideways.

python worker/make_test_job.py <job_dir> <solver> <device> [frames] [layers] [resolution]
"""

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from job import Cloth, Collider, Job, JobSettings, save_job


def sheet(n: int, side: float, z: float, angle: float) -> Cloth:
    u = np.linspace(-side / 2, side / 2, n)
    x, y = np.meshgrid(u, u, indexing="ij")
    c, s = np.cos(angle), np.sin(angle)
    verts = np.stack((c * x - s * y, s * x + c * y, np.full_like(x, z)), -1).reshape(-1, 3)
    i = np.arange(n - 1)[:, None] * n + np.arange(n - 1)[None, :]
    tris = np.concatenate([np.stack((i, i + n, i + 1), -1), np.stack((i + 1, i + n, i + n + 1), -1)]).reshape(-1, 3)
    return Cloth(verts.astype(np.float32), tris.astype(np.int32), np.zeros(0, np.int32))


def icosphere(subdivisions: int):
    t = (1 + 5**0.5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
         (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    verts = [np.array(p, float) / np.linalg.norm(p) for p in v]
    for _ in range(subdivisions):
        cache, faces = {}, []
        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                m = verts[a] + verts[b]
                verts.append(m / np.linalg.norm(m))
                cache[key] = len(verts) - 1
            return cache[key]
        for a, b, c in f:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        f = faces
    return np.array(verts, np.float32), np.array(f, np.int32)


def main():
    out, solver, device = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    frames = int(sys.argv[4]) if len(sys.argv) > 4 else 120
    layers = int(sys.argv[5]) if len(sys.argv) > 5 else 2
    n = int(sys.argv[6]) if len(sys.argv) > 6 else 41
    cloths = [sheet(n, 1.0, 0.45 + 0.01 * k, np.deg2rad(20 * k)) for k in range(layers)]
    sv, st = icosphere(3)
    radius = 0.25
    t = np.arange(frames + 1) / 60.0
    shift = np.clip(t - 1.0, 0.0, None) * 0.3
    sphere = np.stack([sv * radius + np.array([dx, 0.0, 0.0], np.float32) for dx in shift])
    settings = JobSettings(solver=solver, device=device, frames=frames)
    save_job(out, Job(settings, cloths, [Collider(sphere.astype(np.float32), st)]))
    print("wrote", out, sum(len(c.verts) for c in cloths), "cloth verts", len(sv), "collider verts")


if __name__ == "__main__":
    main()
