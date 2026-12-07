# SPDX-License-Identifier: Apache-2.0
"""Backend that drives NeDO-Metal (github.com/eDeveloperOZ/NeDO-Metal), an MLX + Metal port of NeDO with
self-contact, on the Apple GPU. Run the worker with the Python of NeDO-Metal's uv environment (see
spikes/nedo_metal/README.md).

NeDO-Metal's two-layer solver loads the authors' stair scene from disk. This backend builds the same in-memory
Sequence from the job instead and steps it with NeDO-Metal's MetalSolver, so the vendored code stays unpatched.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np

from backends.nedo_official import to_blender, to_nedo

# The garment network runs in half precision, as in NeDO-Metal's two-layer run.
HALF_PRECISION_LAYERS = ("input_encoder", "blocks", "output_norm", "direction_head")


def run(job, progress) -> list[np.ndarray]:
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

    steps_per_frame = round(1.0 / (s.fps * DT))
    if abs(steps_per_frame * s.fps * DT - 1.0) > 1e-6:
        raise ValueError(f"fps {s.fps} is not a divisor of the NeDO step rate {1.0 / DT:g} Hz")

    offsets = np.cumsum([0] + [len(c.verts) for c in job.cloths])
    rest = np.concatenate([to_nedo(c.verts) for c in job.cloths]).astype(np.float32)
    faces = np.concatenate([c.tris + o for c, o in zip(job.cloths, offsets)]).astype(np.int32)
    components = np.repeat(np.arange(len(job.cloths), dtype=np.int32), np.diff(offsets))
    pinned = np.zeros(len(rest), dtype=bool)
    for c, o in zip(job.cloths, offsets):
        pinned[c.pinned + o] = True

    body_offsets = np.cumsum([0] + [c.verts.shape[1] for c in job.colliders])
    bodies = np.concatenate([to_nedo(c.verts) for c in job.colliders], axis=1).astype(np.float32)
    body_faces = np.concatenate([c.tris + o for c, o in zip(job.colliders, body_offsets)]).astype(np.int32)
    times = np.arange(s.frames + 1) / s.fps
    scene = Sequence(rest, rest.copy(), np.zeros_like(rest), faces, components, bodies, times, body_faces)

    mx.set_default_device(mx.gpu)
    with ThreadPoolExecutor(max_workers=CPU_WORKERS) as workers:
        geo = MetalSolver(scene, workers)
        network = load_optimizer(GarmentOptimizer)
        for name in HALF_PRECISION_LAYERS:
            layers = getattr(network, name)
            for layer in layers if isinstance(layers, list) else [layers]:
                layer.set_dtype(mx.float16)
        mx.eval(network.parameters())
        graph = graph_neighbors(geo.edge_ids, geo.n)
        pins = mx.array(pinned)

        # Pinned vertices start at rest with zero velocity, so a zero update keeps them at rest.
        @mx.compile
        def predict(gradient, history):
            update, (raw, _, scale) = network(gradient, history, pins, graph)
            return mx.where(pins[:, None], 0, update), raw, scale

        x, v = rest.copy(), np.zeros_like(rest)
        history = initial_history(mx.array(x))
        frames = [rest.copy()]
        for frame in range(1, s.frames + 1):
            for step in range((frame - 1) * steps_per_frame + 1, frame * steps_per_frame + 1):
                previous = array(x, wp.vec3)
                geo.prepare_body(previous, scene.body_at(step - 1), scene.body_at(step))
                nxt, history = geo.advance(previous, x + DT * v, history, predict, s.iterations)
                if not np.isfinite(nxt).all():
                    raise FloatingPointError(f"nonfinite cloth state at frame {frame}, NeDO step {step}")
                v, x = (nxt - x) / DT, nxt
            frames.append(x.copy())
            progress(frame)
    positions = to_blender(np.stack(frames)).astype(np.float32)
    return [positions[:, a:b] for a, b in zip(offsets[:-1], offsets[1:])]
