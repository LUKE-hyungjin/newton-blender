# SPDX-License-Identifier: Apache-2.0
"""Backend that drives NeDO-Metal (github.com/eDeveloperOZ/NeDO-Metal), an MLX + Metal port of NeDO with
self-contact, on the Apple GPU. Run the worker with the Python of NeDO-Metal's uv environment, which
scripts/setup_mac.sh makes in .envs/nedo-metal.

NeDO-Metal's two-layer solver loads the authors' stair scene from disk. This backend builds the same in-memory
Sequence from the job instead and steps it with NeDO-Metal's MetalSolver, so the vendored code stays unpatched.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np

from backends.nedo_official import to_blender, to_nedo

# The garment network runs in half precision, as in NeDO-Metal's two-layer run.
HALF_PRECISION_LAYERS = ("input_encoder", "blocks", "output_norm", "direction_head")


def frame_steps(frame: int, fps: int, step_rate: int) -> list[float]:
    """Where each solver step of a frame ends, as a fraction of the frame (0 = frame start, 1 = frame end).

    NeDO was trained at a fixed step (1/300 s) and always steps at it. A frame gets the steps whose end time falls
    inside it, so 24 fps alternates 12 and 13 steps, and each collider position is taken at the step's own time."""
    first, last = frame * step_rate // fps + 1, (frame + 1) * step_rate // fps
    return [n * fps / step_rate - frame for n in range(first, last + 1)]


def collider_frame(colliders, frame: int) -> np.ndarray:
    return np.concatenate([c.verts[frame] for c in colliders])


class Stepper:
    """Advances the cloth one Blender frame at a time, given the colliders at the start and end of the frame.
    Used by both the batch bake and the live worker."""

    def __init__(self, job):
        s = job.settings
        if s.device != "metal":
            raise ValueError(f"nedo_metal runs on the Apple GPU only; set the device to metal, not {s.device}")
        if tuple(s.gravity) != (0.0, 0.0, -9.81):
            raise ValueError(f"NeDO-Metal's kernels hard-code gravity (0, 0, -9.81), got {tuple(s.gravity)}")
        if not job.colliders:
            raise ValueError("nedo_metal needs at least one collider")

        import mlx.core as mx
        import warp as wp

        from nedo_metal.network import graph_neighbors, initial_history, load_optimizer
        from nedo_metal.two_layers.collision import CPU_WORKERS, array
        from nedo_metal.two_layers.garment_network import GarmentOptimizer
        from nedo_metal.two_layers.metal_solver import MetalSolver
        from nedo_metal.two_layers.scene import DT, Sequence

        self.mx, self.wp, self.array, self.initial_history, self.dt = mx, wp, array, initial_history, DT
        self.iterations = s.iterations
        self.fps, self.step_rate = s.fps, round(1.0 / DT)

        self.offsets = np.cumsum([0] + [len(c.verts) for c in job.cloths])
        self.rest = np.concatenate([to_nedo(c.verts) for c in job.cloths]).astype(np.float32)
        faces = np.concatenate([c.tris + o for c, o in zip(job.cloths, self.offsets)]).astype(np.int32)
        components = np.repeat(np.arange(len(job.cloths), dtype=np.int32), np.diff(self.offsets))
        pinned = np.zeros(len(self.rest), dtype=bool)
        for c, o in zip(job.cloths, self.offsets):
            pinned[c.pinned + o] = True

        body_offsets = np.cumsum([0] + [c.verts.shape[1] for c in job.colliders])
        bodies = to_nedo(collider_frame(job.colliders, 0))[None].repeat(2, axis=0).astype(np.float32)
        body_faces = np.concatenate([c.tris + o for c, o in zip(job.colliders, body_offsets)]).astype(np.int32)
        scene = Sequence(self.rest, self.rest.copy(), np.zeros_like(self.rest), faces, components, bodies, np.array([0.0, 1.0]), body_faces)

        mx.set_default_device(mx.gpu)
        self.workers = ThreadPoolExecutor(max_workers=CPU_WORKERS)
        self.geo = MetalSolver(scene, self.workers)
        network = load_optimizer(GarmentOptimizer)
        for name in HALF_PRECISION_LAYERS:
            layers = getattr(network, name)
            for layer in layers if isinstance(layers, list) else [layers]:
                layer.set_dtype(mx.float16)
        mx.eval(network.parameters())
        graph = graph_neighbors(self.geo.edge_ids, self.geo.n)
        pins = mx.array(pinned)

        # Pinned vertices start at rest with zero velocity, so a zero update keeps them at rest.
        @mx.compile
        def predict(gradient, history):
            update, (raw, _, scale) = network(gradient, history, pins, graph)
            return mx.where(pins[:, None], 0, update), raw, scale

        self.predict = predict
        self.reset()

    def reset(self) -> None:
        self.frame = 0
        self.body = None
        self.x, self.v = self.rest.copy(), np.zeros_like(self.rest)
        self.history = self.initial_history(self.mx.array(self.x))

    def step(self, body_start: np.ndarray, body_end: np.ndarray) -> list[np.ndarray]:
        """Advance one frame. Bodies are all collider vertices concatenated, in Blender space. Returns per-cloth
        Blender-space positions."""
        body_start, body_end = to_nedo(body_start).astype(np.float32), to_nedo(body_end).astype(np.float32)
        fractions = frame_steps(self.frame, self.fps, self.step_rate)
        self.frame += 1
        for w in fractions:
            a = body_start if self.body is None else self.body
            b = body_start + (body_end - body_start) * np.float32(w)
            self.body = b
            previous = self.array(self.x, self.wp.vec3)
            self.geo.prepare_body(previous, a, b)
            nxt, self.history = self.geo.advance(previous, self.x + self.dt * self.v, self.history, self.predict, self.iterations)
            if not np.isfinite(nxt).all():
                raise FloatingPointError("nonfinite cloth state")
            self.v, self.x = (nxt - self.x) / self.dt, nxt
        return self.cloths()

    def cloths(self) -> list[np.ndarray]:
        out = to_blender(self.x).astype(np.float32)
        return [out[a:b] for a, b in zip(self.offsets[:-1], self.offsets[1:])]

    def close(self) -> None:
        self.workers.shutdown()


def run(job, progress) -> list[np.ndarray]:
    stepper = Stepper(job)
    try:
        frames = [stepper.cloths()]
        for frame in range(1, job.settings.frames + 1):
            frames.append(stepper.step(collider_frame(job.colliders, frame - 1), collider_frame(job.colliders, frame)))
            progress(frame)
    finally:
        stepper.close()
    return [np.stack([f[i] for f in frames]) for i in range(len(job.cloths))]
