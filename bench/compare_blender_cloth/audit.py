# SPDX-License-Identifier: Apache-2.0
"""Score a baked run: intersecting triangle pairs, cloth vertices inside colliders, and edge stretch.

Adapted from spikes/nedo_metal/audit.py, with two changes. It reads only cloth_<i>.npz and result_<i>.npy, so it
also scores Blender Cloth runs, which have no job.json. It scores every contender against the same reference
colliders, the meshes the user sees (refs.npz from scene.py), not each solver's own collider or stand-in.

    python audit.py <job_dir> <refs.npz> [stride]

"self" counts pairs within one sheet, "layer" pairs between sheets, "body" sheet-collider pairs, "inside" sheet
vertices with a winding number above 0.5 in any collider.
"""

import json
import pathlib
import sys

import igl
import numpy as np
from igl.copyleft.cgal import intersect_other, remesh_self_intersections

METRICS = ("self", "layer", "body", "inside")


def load_cloths(job_dir):
    cloths, i = [], 0
    while (job_dir / f"cloth_{i}.npz").exists():
        rest = np.load(job_dir / f"cloth_{i}.npz")
        cloths.append((rest["tris"].astype(np.int64), np.load(job_dir / f"result_{i}.npy")))
        i += 1
    return cloths


def stretch(cloths):
    """Edge length at the last frame over the rest length (frame 0), over every triangle edge of every sheet."""
    ratios = []
    for tris, p in cloths:
        e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
        ratios.append(np.linalg.norm(p[-1, e[:, 0]] - p[-1, e[:, 1]], axis=1) / np.linalg.norm(p[0, e[:, 0]] - p[0, e[:, 1]], axis=1))
    ratios = np.concatenate(ratios)
    return {"p99": float(np.quantile(ratios, 0.99)), "max": float(ratios.max())}


def score(job_dir, refs_path, stride=10):
    cloths = load_cloths(pathlib.Path(job_dir))
    refs = np.load(refs_path)
    colliders = [(refs[f"verts_{j}"].astype(np.float64), refs[f"tris_{j}"].astype(np.int64)) for j in range(len(refs["names"]))]
    last = cloths[0][1].shape[0] - 1
    offsets = np.cumsum([0] + [p.shape[1] for _, p in cloths])
    faces = np.concatenate([tris + o for (tris, _), o in zip(cloths, offsets)])
    sheet = np.repeat(np.arange(len(cloths)), [len(tris) for tris, _ in cloths])
    positions = np.concatenate([p for _, p in cloths], axis=1).astype(np.float64)

    per_frame = []
    for f in sorted(set(range(0, last + 1, stride)) | {last}):
        pairs = remesh_self_intersections(positions[f], faces, detect_only=True)[2]
        layer = int(np.count_nonzero(sheet[pairs[:, 0]] != sheet[pairs[:, 1]])) if len(pairs) else 0
        row = {"frame": f, "self": len(pairs) - layer, "layer": layer, "body": 0, "inside": 0, "min_signed_dist_m": []}
        for verts, tris in colliders:
            row["body"] += len(intersect_other(positions[f], faces, verts[f], tris, detect_only=True)[0])
            row["inside"] += int(np.count_nonzero(igl.winding_number(verts[f], tris, positions[f]) > 0.5))
            row["min_signed_dist_m"].append(round(float(igl.signed_distance(positions[f], verts[f], tris)[0].min()), 4))
        per_frame.append(row)

    summary = {m: {"max": max(r[m] for r in per_frame), "frames_with_any": sum(r[m] > 0 for r in per_frame)} for m in METRICS}
    return {
        "finite": bool(np.isfinite(positions).all()),
        "audited_frames": len(per_frame),
        "collider_names": [str(n) for n in refs["names"]],
        "summary": summary,
        "stretch_last_frame": stretch(cloths),
        # A sheet that stays on the collider ends within about 0.7 m of the scene center; flown-off cloth does not.
        "last_frame_max_radius_m": float(np.linalg.norm(positions[-1, :, :2], axis=1).max()),
        "per_frame": per_frame,
    }


if __name__ == "__main__":
    result = score(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 10)
    print(json.dumps({k: v for k, v in result.items() if k != "per_frame"}, indent=2))
    for row in result["per_frame"]:
        print(row)
