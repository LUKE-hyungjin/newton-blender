# SPDX-License-Identifier: Apache-2.0
"""Audit a finished job: finiteness, edge stretch, intersecting triangle pairs and cloth vertices inside colliders.

Run it with the NeDO-Metal environment synced with `--extra intersections` (libigl):
    python spikes/nedo_metal/audit.py <job_dir> [stride]

The pair counts use the same libigl CGAL calls as NeDO-Metal's benchmarks/audit_two_layers.py.
"self" counts pairs within one cloth, "layer" pairs between cloths, "body" cloth-collider pairs.
"""

import pathlib
import sys

import igl
import numpy as np
from igl.copyleft.cgal import intersect_other, remesh_self_intersections

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "worker"))
from job import load_job, load_result, read_progress

job_dir = pathlib.Path(sys.argv[1])
stride = int(sys.argv[2]) if len(sys.argv) > 2 else 20
job = load_job(job_dir)
print("progress", read_progress(job_dir))
results = [load_result(job_dir, i) for i in range(len(job.cloths))]
for i, (c, p) in enumerate(zip(job.cloths, results)):
    e = np.concatenate([c.tris[:, [0, 1]], c.tris[:, [1, 2]], c.tris[:, [2, 0]]])
    ratio = np.linalg.norm(p[-1, e[:, 0]] - p[-1, e[:, 1]], axis=1) / np.linalg.norm(p[0, e[:, 0]] - p[0, e[:, 1]], axis=1)
    print(f"cloth {i}: finite {np.isfinite(p).all()}, last-frame stretch p99 {np.quantile(ratio, 0.99):.3f} max {ratio.max():.3f}")

offsets = np.cumsum([0] + [len(c.verts) for c in job.cloths])
faces = np.concatenate([c.tris + o for c, o in zip(job.cloths, offsets)]).astype(np.int64)
layer = np.repeat(np.arange(len(job.cloths)), [len(c.tris) for c in job.cloths])
cloth = np.concatenate(results, axis=1).astype(np.float64)
counts = []
for f in sorted(set(range(0, job.settings.frames + 1, stride)) | {job.settings.frames}):
    pairs = remesh_self_intersections(cloth[f], faces, detect_only=True)[2]
    cross = int(np.count_nonzero(layer[pairs[:, 0]] != layer[pairs[:, 1]])) if len(pairs) else 0
    line, body, inside = f"frame {f:4d}: self {len(pairs) - cross} layer {cross}", 0, 0
    for j, col in enumerate(job.colliders):
        verts, tris = col.verts[f].astype(np.float64), col.tris.astype(np.int64)
        body += len(intersect_other(cloth[f], faces, verts, tris, detect_only=True)[0])
        n = int(np.count_nonzero(igl.winding_number(verts, tris, cloth[f]) > 0.5))
        inside += n
        line += f" | collider {j}: verts inside {n}, min signed dist {igl.signed_distance(cloth[f], verts, tris)[0].min():.4f} m"
    counts.append((len(pairs) - cross, cross, body, inside))
    print(line.replace(" |", f" body {body} |", 1))
counts = np.array(counts)
print("frames", len(counts), "| [self, layer, body, inside] max", counts.max(0).tolist(), "frames with any", (counts > 0).sum(0).tolist())
