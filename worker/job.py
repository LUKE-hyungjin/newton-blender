# SPDX-License-Identifier: Apache-2.0
"""Job format shared by the Blender add-on and the simulation worker.

A job is a directory:

    job.json            settings (see JobSettings)
    cloth_<i>.npz       verts [N,3] f32 (world space, first frame), tris [T,3] i32, pinned [P] i32
    collider_<j>.npz    verts [F+1,M,3] f32 (world space, one row per frame), tris [K,3] i32
    progress.json       written by the worker: {"frame", "frames", "ms_per_frame", "status", "error"}
    result_<i>.npy      written by the worker: positions [F+1,N,3] f32, one per cloth

Frame 0 is the start state. The worker simulates frames 1..F. Units are meters, Z up, the Blender convention.
This module only needs numpy so both Blender's Python and the worker's Python can import it.
"""

from __future__ import annotations

import dataclasses
import json
import pathlib

import numpy as np

SOLVERS = ("newton_vbd", "newton_xpbd", "nedo_official", "nedo_metal")
DEVICES = ("cpu", "metal", "cuda")


@dataclasses.dataclass
class Cloth:
    verts: np.ndarray
    tris: np.ndarray
    pinned: np.ndarray


@dataclasses.dataclass
class Collider:
    verts: np.ndarray
    tris: np.ndarray


@dataclasses.dataclass
class JobSettings:
    solver: str
    device: str
    frames: int
    fps: int = 60
    substeps: int = 5
    iterations: int = 10
    self_contact: bool = True
    gravity: tuple[float, float, float] = (0.0, 0.0, -9.81)

    def __post_init__(self):
        if self.solver not in SOLVERS:
            raise ValueError(f"unknown solver {self.solver!r}, expected one of {SOLVERS}")
        if self.device not in DEVICES:
            raise ValueError(f"unknown device {self.device!r}, expected one of {DEVICES}")


@dataclasses.dataclass
class Job:
    settings: JobSettings
    cloths: list[Cloth]
    colliders: list[Collider]


def save_job(path: pathlib.Path, job: Job) -> None:
    path.mkdir(parents=True, exist_ok=True)
    settings = dataclasses.asdict(job.settings)
    settings["num_cloths"], settings["num_colliders"] = len(job.cloths), len(job.colliders)
    (path / "job.json").write_text(json.dumps(settings, indent=2))
    for i, c in enumerate(job.cloths):
        np.savez(path / f"cloth_{i}.npz", verts=c.verts.astype(np.float32), tris=c.tris.astype(np.int32), pinned=c.pinned.astype(np.int32))
    for j, c in enumerate(job.colliders):
        np.savez(path / f"collider_{j}.npz", verts=c.verts.astype(np.float32), tris=c.tris.astype(np.int32))


def load_job(path: pathlib.Path) -> Job:
    raw = json.loads((path / "job.json").read_text())
    n_cloths, n_colliders = raw.pop("num_cloths"), raw.pop("num_colliders")
    raw["gravity"] = tuple(raw["gravity"])
    settings = JobSettings(**raw)
    cloths = []
    for i in range(n_cloths):
        d = np.load(path / f"cloth_{i}.npz")
        cloths.append(Cloth(d["verts"], d["tris"], d["pinned"]))
    colliders = []
    for j in range(n_colliders):
        d = np.load(path / f"collider_{j}.npz")
        if d["verts"].shape[0] != settings.frames + 1:
            raise ValueError(f"collider_{j}: {d['verts'].shape[0]} frames, expected {settings.frames + 1}")
        colliders.append(Collider(d["verts"], d["tris"]))
    return Job(settings, cloths, colliders)


def write_progress(path: pathlib.Path, frame: int, frames: int, ms_per_frame: float, status: str, error: str = "") -> None:
    tmp = path / "progress.json.tmp"
    tmp.write_text(json.dumps({"frame": frame, "frames": frames, "ms_per_frame": ms_per_frame, "status": status, "error": error}))
    tmp.replace(path / "progress.json")


def read_progress(path: pathlib.Path) -> dict | None:
    try:
        return json.loads((path / "progress.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_result(path: pathlib.Path, index: int, positions: np.ndarray) -> None:
    np.save(path / f"result_{index}.npy", positions.astype(np.float32))


def load_result(path: pathlib.Path, index: int) -> np.ndarray:
    return np.load(path / f"result_{index}.npy")
