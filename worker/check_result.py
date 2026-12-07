# SPDX-License-Identifier: Apache-2.0
"""Print sanity numbers for a finished job: finiteness, sphere-collider clearance per cloth, edge stretch."""
import pathlib, sys
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from job import load_job, load_result, read_progress

job_dir = pathlib.Path(sys.argv[1])
job = load_job(job_dir)
print("progress", read_progress(job_dir))
for i, cloth in enumerate(job.cloths):
    p = load_result(job_dir, i)
    e = np.concatenate([cloth.tris[:, [0, 1]], cloth.tris[:, [1, 2]], cloth.tris[:, [2, 0]]])
    l0 = np.linalg.norm(p[0, e[:, 0]] - p[0, e[:, 1]], axis=1)
    l1 = np.linalg.norm(p[-1, e[:, 0]] - p[-1, e[:, 1]], axis=1)
    line = f"cloth {i}: shape {p.shape} finite {np.isfinite(p).all()} z range {p[-1,:,2].min():.3f}..{p[-1,:,2].max():.3f} stretch p99 {np.quantile(l1/l0,0.99):.3f} max {(l1/l0).max():.3f}"
    for j, col in enumerate(job.colliders):
        c = col.verts.mean(axis=1)
        r = np.linalg.norm(col.verts[0] - c[0], axis=1).mean()
        d = np.linalg.norm(p - c[:, None], axis=2).min()
        line += f" | collider {j} radius {r:.3f} min dist {d:.4f}"
    print(line)
