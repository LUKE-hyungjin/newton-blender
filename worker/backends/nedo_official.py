# SPDX-License-Identifier: Apache-2.0
"""Backend that drives the official NeDO code (github.com/zhojyu/nedo) unmodified on CUDA, or with
spikes/phase0/nedo/cpu.patch applied on CPU. Set NEDO_ROOT to the checkout.

On CPU the official cloth-cloth detector (Triton) is unavailable, so self-contact and DAT are off there.
"""

from __future__ import annotations

import os
import pathlib
import sys
from dataclasses import replace

import numpy as np


def to_nedo(p: np.ndarray) -> np.ndarray:
    """Blender Z-up (x, y, z) -> NeDO Y-up (x, z, -y). A proper rotation, so triangle winding is kept."""
    return np.stack((p[..., 0], p[..., 2], -p[..., 1]), axis=-1)


def to_blender(p: np.ndarray) -> np.ndarray:
    return np.stack((p[..., 0], -p[..., 2], p[..., 1]), axis=-1)


def run(job, progress) -> list[np.ndarray]:
    root = pathlib.Path(os.environ["NEDO_ROOT"]).resolve()
    sys.path.insert(0, str(root))
    import torch

    from nedo.config import inference_weights, load_checkpoint, load_config
    from nedo.model import ModelBuilder
    from nedo.nn.network import LearnedOptimizer
    from nedo.solver.solver import Solver
    from nedo.state import Control, State

    s = job.settings
    cuda = s.device == "cuda"
    if s.device == "metal":
        raise ValueError("the official NeDO code has no Metal path; use the nedo_warp solver for Metal")
    device = torch.device("cuda" if cuda else "cpu")
    self_contact = s.self_contact and cuda

    config = load_config(root / "config.yaml")
    physics = config.physics if self_contact else replace(config.physics, cloth_contact_stiffness=0.0)
    config = replace(
        config,
        physics=physics,
        solver=replace(config.solver, iterations=s.iterations, cuda_graph=cuda, dat=self_contact, reuse_contacts=self_contact),
    )
    steps_per_frame = round(1.0 / (s.fps * config.physics.dt))
    if abs(steps_per_frame * s.fps * config.physics.dt - 1.0) > 1e-6:
        raise ValueError(f"fps {s.fps} is not a divisor of the NeDO step rate {1.0 / config.physics.dt:g} Hz")

    offsets = np.cumsum([0] + [len(c.verts) for c in job.cloths])
    rest = np.concatenate([to_nedo(c.verts) for c in job.cloths])
    faces = np.concatenate([c.tris + o for c, o in zip(job.cloths, offsets)])
    pinned = np.zeros(len(rest), dtype=bool)
    for c, o in zip(job.cloths, offsets):
        pinned[c.pinned + o] = True

    if job.colliders:
        body_offsets = np.cumsum([0] + [c.verts.shape[1] for c in job.colliders])
        body = np.concatenate([to_nedo(c.verts) for c in job.colliders], axis=1)
        body_faces = np.concatenate([c.tris + o for c, o in zip(job.colliders, body_offsets)])
    else:
        body = np.zeros((s.frames + 1, 0, 3), dtype=np.float32)
        body_faces = np.zeros((0, 3), dtype=np.int64)

    t = lambda a, dtype=torch.float32: torch.as_tensor(np.ascontiguousarray(a), dtype=dtype, device=device)
    rest_t, body_t = t(rest), t(body)
    model = ModelBuilder(rest_t, t(faces, torch.long), pinned=t(pinned, torch.bool)).build(
        config.material, config.physics, filter_rings=config.solver.filter_rings
    )
    weights = inference_weights(load_checkpoint(root / "checkpoints" / "2026-12-05.pt"))
    network = LearnedOptimizer(**weights["config"]["network"]).to(device).eval()
    network.load_state_dict(weights["network"])
    solver = Solver(model, network, t(body_faces, torch.long), config=config.solver)

    pin_targets = rest_t[solver.pin_indices] if solver.has_pins else None
    state = State(rest_t.clone(), torch.zeros_like(rest_t))
    frames = [rest.copy()]
    previous = body_t[0]
    with torch.no_grad():
        for frame in range(1, s.frames + 1):
            controls = []
            for k in range(1, steps_per_frame + 1):
                current = torch.lerp(body_t[frame - 1], body_t[frame], k / steps_per_frame)
                controls.append(Control(previous, current, pin_targets, None))
                previous = current
            solver.step_many(state, controls, compute_last_energy=False)
            frames.append(state.positions.cpu().numpy())
            progress(frame)
    positions = to_blender(np.stack(frames)).astype(np.float32)
    return [positions[:, a:b] for a, b in zip(offsets[:-1], offsets[1:])]
