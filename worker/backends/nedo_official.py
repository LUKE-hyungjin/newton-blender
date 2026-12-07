# SPDX-License-Identifier: Apache-2.0
"""Backend that drives the official NeDO code (github.com/zhojyu/nedo) unmodified, on CUDA: natively on Windows with
triton-windows, or under WSL2. Set NEDO_ROOT to the checkout. Its cloth-cloth contact search is written in Triton, so it
needs an NVIDIA GPU.
"""

from __future__ import annotations

import os
import pathlib
import sys
from dataclasses import replace

import numpy as np


BODY_CONTACT_RADIUS = 0.005


def frame_steps(frame: int, fps: int, step_rate: int) -> list[float]:
    """Same as backends.nedo_metal.frame_steps; repeated so this backend needs no MLX import."""
    first, last = frame * step_rate // fps + 1, (frame + 1) * step_rate // fps
    return [n * fps / step_rate - frame for n in range(first, last + 1)]


def to_nedo(p: np.ndarray) -> np.ndarray:
    """Blender Z-up (x, y, z) -> NeDO Y-up (x, z, -y). A proper rotation, so triangle winding is kept."""
    return np.stack((p[..., 0], p[..., 2], -p[..., 1]), axis=-1)


def to_blender(p: np.ndarray) -> np.ndarray:
    return np.stack((p[..., 0], -p[..., 2], p[..., 1]), axis=-1)


class Stepper:
    """Advances the cloth one Blender frame at a time, given all collider vertices (Blender space) at the start and
    end of the frame. Used by both the batch bake and the live worker."""

    def __init__(self, job):
        if not os.environ.get("NEDO_ROOT"):
            raise ValueError("set NEDO_ROOT to the official NeDO checkout (the setup scripts put it in .envs/nedo)")
        root = pathlib.Path(os.environ["NEDO_ROOT"]).expanduser().resolve()
        sys.path.insert(0, str(root))
        import torch

        from nedo.config import inference_weights, load_checkpoint, load_config
        from nedo.model import ModelBuilder
        from nedo.nn.network import LearnedOptimizer
        from nedo.solver.solver import Solver
        from nedo.state import Control, State

        s = job.settings
        if s.device != "cuda":
            raise ValueError(f"the official NeDO code runs on CUDA only, not {s.device}; use nedo_metal on a Mac")
        self.torch, self.Control, self.State = torch, Control, State
        self.device = torch.device("cuda")

        config = load_config(root / "config.yaml")
        # The base config keeps cloth 2 mm off bodies; NeDO-Metal uses 5 mm, and the authors' own garment scenes use
        # 3 to 8 mm. 5 mm makes both platforms look the same and hides more of a sharp collider's edges.
        physics = replace(config.physics, body_contact_radius=BODY_CONTACT_RADIUS)
        if not s.self_contact:
            physics = replace(physics, cloth_contact_stiffness=0.0)
        config = replace(
            config,
            physics=physics,
            solver=replace(config.solver, iterations=s.iterations, cuda_graph=True, dat=s.self_contact, reuse_contacts=s.self_contact),
        )
        self.fps, self.step_rate = s.fps, round(1.0 / config.physics.dt)

        self.offsets = np.cumsum([0] + [len(c.verts) for c in job.cloths])
        rest = np.concatenate([to_nedo(c.verts) for c in job.cloths])
        faces = np.concatenate([c.tris + o for c, o in zip(job.cloths, self.offsets)])
        pinned = np.zeros(len(rest), dtype=bool)
        for c, o in zip(job.cloths, self.offsets):
            pinned[c.pinned + o] = True
        body_offsets = np.cumsum([0] + [c.verts.shape[1] for c in job.colliders])
        body_faces = (
            np.concatenate([c.tris + o for c, o in zip(job.colliders, body_offsets)]) if job.colliders else np.zeros((0, 3), np.int64)
        )

        self.rest_t = self.tensor(rest)
        model = ModelBuilder(self.rest_t, self.tensor(faces, torch.long), pinned=self.tensor(pinned, torch.bool)).build(
            config.material, config.physics, filter_rings=config.solver.filter_rings
        )
        weights = inference_weights(load_checkpoint(root / "checkpoints" / "2026-12-05.pt"))
        network = LearnedOptimizer(**weights["config"]["network"]).to(self.device).eval()
        network.load_state_dict(weights["network"])
        self.solver = Solver(model, network, self.tensor(body_faces, torch.long), config=config.solver)
        self.pin_targets = self.rest_t[self.solver.pin_indices] if self.solver.has_pins else None
        self.reset()

    def tensor(self, a, dtype=None):
        return self.torch.as_tensor(np.ascontiguousarray(a), dtype=dtype or self.torch.float32, device=self.device)

    def reset(self) -> None:
        self.frame = 0
        self.body = None
        self.state = self.State(self.rest_t.clone(), self.torch.zeros_like(self.rest_t))

    def step(self, body_start: np.ndarray, body_end: np.ndarray) -> list[np.ndarray]:
        start, end = self.tensor(to_nedo(body_start)), self.tensor(to_nedo(body_end))
        previous = start if self.body is None else self.body
        controls = []
        for w in frame_steps(self.frame, self.fps, self.step_rate):
            current = self.torch.lerp(start, end, w)
            controls.append(self.Control(previous, current, self.pin_targets, None))
            previous = current
        self.body = previous
        self.frame += 1
        with self.torch.no_grad():
            self.solver.step_many(self.state, controls, compute_last_energy=False)
        cloths = self.cloths()
        if not all(np.isfinite(c).all() for c in cloths):
            raise FloatingPointError("nonfinite cloth state")
        return cloths

    def cloths(self) -> list[np.ndarray]:
        out = to_blender(self.state.positions.cpu().numpy()).astype(np.float32)
        return [out[a:b] for a, b in zip(self.offsets[:-1], self.offsets[1:])]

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
