"""Phase 0 spike: NeDO pretrained weights on a Blender-style grid sheet, CPU only.

Throwaway. Run with the spike venv:
  .venv/bin/python spike.py nedo --variant a --iters 5
  .venv/bin/python spike.py ref  --variant a
  .venv/bin/python spike.py timing --variant a --iters 20
"""
import argparse
from dataclasses import replace
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor" / "nedo"
OUT = HERE / "out"
sys.path.insert(0, str(VENDOR))

import warp as wp  # noqa: E402

wp.config.quiet = True

from nedo.config import inference_weights, load_checkpoint, load_config  # noqa: E402
from nedo.model import ModelBuilder  # noqa: E402
from nedo.nn.network import LearnedOptimizer  # noqa: E402
from nedo.solver.solver import Solver  # noqa: E402
from nedo.state import Control, State  # noqa: E402

FPS = 60
FRAMES = 120
VARIANTS = {  # name: (grid points per side, side length in m)
    "a": (50, 1.0),
    "b": (100, 1.0),
    "c01": (50, 0.1),
    "c5": (50, 5.0),
}


def sheet(n, side):
    """Flat square in the XZ plane at y=0 (NeDO is y-up), uniform diagonals like a triangulated Blender grid."""
    u = np.linspace(-side / 2, side / 2, n)
    x, z = np.meshgrid(u, u, indexing="ij")
    rest = np.stack((x, np.zeros_like(x), z), axis=-1).reshape(-1, 3)
    a = np.arange(n * n).reshape(n, n)[:-1, :-1].ravel()
    b = a + n
    faces = np.stack((np.stack((a, b + 1, b), 1), np.stack((a, a + 1, b + 1), 1)), 1).reshape(-1, 3)
    pins = np.array([0, (n - 1) * n])  # two adjacent corners on the z = -side/2 edge
    return rest, faces, pins


def build(variant, iters):
    n, side = VARIANTS[variant]
    rest_np, faces_np, pins_np = sheet(n, side)
    config = load_config(VENDOR / "config.yaml")
    config = replace(
        config,
        physics=replace(config.physics, cloth_contact_stiffness=0.0, body_contact_stiffness=0.0),
        solver=replace(config.solver, iterations=iters, cuda_graph=False, dat=False, reuse_contacts=False),
    )
    rest = torch.tensor(rest_np, dtype=torch.float32)
    faces = torch.tensor(faces_np, dtype=torch.long)
    pinned = torch.zeros(len(rest), dtype=torch.bool)
    pinned[pins_np] = True
    model = ModelBuilder(rest, faces, pinned=pinned).build(
        config.material, config.physics, filter_rings=config.solver.filter_rings)
    weights = inference_weights(load_checkpoint(VENDOR / "checkpoints" / "2026-12-05.pt"))
    network = LearnedOptimizer(**weights["config"]["network"]).eval()
    network.load_state_dict(weights["network"])
    solver = Solver(model, network, torch.empty((0, 3), dtype=torch.long), config=config.solver)
    empty = torch.empty((0, 3))
    control = Control(empty, empty, rest[pinned].clone())
    return dict(n=n, side=side, config=config, model=model, solver=solver, control=control,
                rest=rest, faces=faces_np, pinned=pinned, substeps=round(1 / (FPS * config.physics.dt)))


class Energy64:
    """The same incremental potential as nedo/energy/kernels.py (no contact), in float64 torch for the reference."""

    def __init__(self, model):
        self.mass = model.vertex_mass.double()
        self.faces = model.faces.long()
        self.dm = model.dm_inverse.double()
        self.area = model.face_area.double()
        self.hinges = model.bending_indices.long()
        self.weight = model.bending_weight.double()
        self.mu = model.material.tri_ke
        self.bulk = model.material.tri_ka + model.material.tri_ke
        self.dt = model.config.dt
        self.gravity = model.config.gravity

    def __call__(self, x, y, baseline=None):
        """Energy up to a constant. A per-element baseline (elastic_terms at the target) keeps float64 cancellation small."""
        d = x - y
        inertia = (self.mass * (d * d).sum(-1)).sum() / (2 * self.dt * self.dt)
        gravity = self.gravity * (self.mass * d[:, 1]).sum()
        stretch, bend = self.elastic_terms(x)
        if baseline is not None:
            stretch, bend = stretch - baseline[0], bend - baseline[1]
        return inertia + gravity + stretch.sum() + bend.sum()

    def elastic_terms(self, x):
        f, dm = self.faces, self.dm
        a, b = x[f[:, 1]] - x[f[:, 0]], x[f[:, 2]] - x[f[:, 0]]
        f0 = a * dm[:, 0, 0, None] + b * dm[:, 1, 0, None]
        f1 = a * dm[:, 0, 1, None] + b * dm[:, 1, 1, None]
        cross = torch.cross(f0, f1, dim=-1)
        ratio = (cross * cross).sum(-1).clamp_min(1e-20).sqrt()
        invariant = (f0 * f0).sum(-1) + (f1 * f1).sum(-1)
        stretch = self.area * (0.5 * self.mu * (invariant - 2 * ratio) + 0.5 * self.bulk * (ratio - 1) ** 2)
        h = self.hinges
        x0, x1, x2, x3 = x[h[:, 0]], x[h[:, 1]], x[h[:, 2]], x[h[:, 3]]
        n1 = torch.nn.functional.normalize(torch.cross(x2 - x0, x3 - x0, dim=-1), dim=-1)
        n2 = torch.nn.functional.normalize(torch.cross(x3 - x1, x2 - x1, dim=-1), dim=-1)
        t = torch.nn.functional.normalize(x3 - x2, dim=-1)
        angle = torch.atan2((t * torch.cross(n1, n2, dim=-1)).sum(-1), (n1 * n2).sum(-1))
        return stretch, 0.5 * self.weight * angle * angle


def _stretch_elem(xf, dm, area, mu, bulk):
    a, b = xf[1] - xf[0], xf[2] - xf[0]
    f0, f1 = a * dm[0, 0] + b * dm[1, 0], a * dm[0, 1] + b * dm[1, 1]
    cross = torch.cross(f0, f1, dim=-1)
    ratio = (cross * cross).sum().clamp_min(1e-20).sqrt()
    return area * (0.5 * mu * ((f0 * f0).sum() + (f1 * f1).sum() - 2 * ratio) + 0.5 * bulk * (ratio - 1) ** 2)


def _bend_elem(xh, weight):
    x0, x1, x2, x3 = xh
    n1 = torch.nn.functional.normalize(torch.cross(x2 - x0, x3 - x0, dim=-1), dim=-1)
    n2 = torch.nn.functional.normalize(torch.cross(x3 - x1, x2 - x1, dim=-1), dim=-1)
    t = torch.nn.functional.normalize(x3 - x2, dim=-1)
    angle = torch.atan2((t * torch.cross(n1, n2, dim=-1)).sum(), (n1 * n2).sum())
    return 0.5 * weight * angle * angle


def _psd(h):
    w, v = torch.linalg.eigh(h)
    return (v * w.clamp_min(0)[..., None, :]) @ v.transpose(-1, -2)


def projected_hessian(e64, x):
    from torch.func import hessian, vmap
    import scipy.sparse as sp
    n = len(x)
    hs = vmap(hessian(_stretch_elem), in_dims=(0, 0, 0, None, None))(
        x[e64.faces], e64.dm, e64.area, e64.mu, e64.bulk).reshape(-1, 9, 9)
    hb = vmap(hessian(_bend_elem), in_dims=(0, 0))(x[e64.hinges], e64.weight).reshape(-1, 12, 12)
    rows, cols, vals = [], [], []
    for h, idx in ((_psd(hs), e64.faces), (_psd(hb), e64.hinges)):
        dof = (3 * idx[:, :, None] + torch.arange(3)).reshape(len(idx), -1)
        rows.append(dof[:, :, None].expand_as(h).reshape(-1))
        cols.append(dof[:, None, :].expand_as(h).reshape(-1))
        vals.append(h.reshape(-1))
    diag = torch.arange(3 * n)
    rows.append(diag)
    cols.append(diag)
    vals.append((e64.mass / e64.dt ** 2).repeat_interleave(3))
    r, c, v = (torch.cat(t).numpy() for t in (rows, cols, vals))
    return sp.csr_matrix((v, (r, c)), shape=(3 * n, 3 * n))


def solve_reference(e64, x0, y, free, rel_tol=1e-6, max_iter=50):
    """Projected Newton (per-element PSD Hessians, sparse direct solve, backtracking) to a tight residual."""
    from scipy.sparse.linalg import spsolve
    x = x0.double().clone()
    yd = y.double()
    baseline = tuple(t.detach() for t in e64.elastic_terms(x))
    dof = (3 * free.nonzero().flatten()[:, None] + torch.arange(3)).reshape(-1).numpy()

    def value_grad(z):
        z = z.clone().requires_grad_(True)
        v = e64(z, yd, baseline)
        (g,) = torch.autograd.grad(v, z)
        return v.item(), g.reshape(-1)[dof]

    value, g = value_grad(x)
    g0 = g.norm().item()
    iters = 0
    while g.norm().item() > rel_tol * g0 and iters < max_iter:
        h = projected_hessian(e64, x)[dof][:, dof]
        step = torch.from_numpy(spsolve(h.tocsc(), -g.numpy()))
        slope = (g * step).sum().item()
        alpha = 1.0
        while True:
            trial = x.clone().reshape(-1)
            trial[dof] += alpha * step
            trial = trial.reshape(-1, 3)
            v, gt = value_grad(trial)
            if v <= value + 1e-4 * alpha * slope or alpha < 1e-8:
                break
            alpha *= 0.5
        x, value, g = trial, v, gt
        iters += 1
    return x, g.norm().item() / g0, iters


def free_norm(g, pinned):
    return g[~pinned].double().norm().item()


def gradient(solver, state, x):
    return solver.energy.gradient(x, state.inertial, state.positions, None,
                                  cloth_pairs=state.collision_snapshot.contacts)


def run_nedo(variant, iters, sample_every, timing_only=False, steps=None):
    s = build(variant, iters)
    solver, model, control, pinned = s["solver"], s["model"], s["control"], s["pinned"]
    e64 = Energy64(model)
    side = s["side"]
    total_steps = steps or FRAMES * s["substeps"]
    state = State(s["rest"].clone(), torch.zeros_like(s["rest"]))
    frames = [state.positions.clone()]
    residuals, samples, timings = [], [], []
    nan_step = None
    for step in range(total_steps):
        with torch.no_grad():
            solver.prepare(state, control)
            x0 = state.candidate.clone()
            curve = []
            for k in range(iters):
                t0 = time.perf_counter()
                inputs = solver.network_inputs(state, state.candidate.detach())
                t1 = time.perf_counter()
                update, history = solver.network_update(inputs)
                t2 = time.perf_counter()
                result = solver.evaluate_update(state, control, update, history, compute_energy=False)
                solver.accept(state, result)
                t3 = time.perf_counter()
                timings.append((t1 - t0, t2 - t1, t3 - t2))
                curve.append(free_norm(inputs["gradient"][0], pinned))
            if not timing_only:
                curve.append(free_norm(gradient(solver, state, state.candidate), pinned))
                residuals.append(curve)
            xk, inertial, current = state.candidate.clone(), state.inertial.clone(), state.positions.clone()
            solver.finish(state)
        if not torch.isfinite(state.positions).all():
            nan_step = step
            break
        if timing_only:
            continue
        if sample_every and step % sample_every == sample_every - 1:
            xs, ref_res, ref_iters = solve_reference(e64, x0, inertial, ~pinned)
            with torch.no_grad():
                g_star = free_norm(solver.energy.gradient(xs.float(), inertial, current, None,
                                                          cloth_pairs=None), pinned)
                e0, ek, es = (e64(v.double(), inertial.double()).item() for v in (x0, xk, xs))
            err = lambda v: (v.double() - xs)[~pinned].norm(dim=-1)  # noqa: E731
            samples.append(dict(
                step=step, ref_rel_residual64=ref_res, ref_iters=ref_iters,
                ref_rel_residual_warp32=g_star / curve[0],
                err0_rms=err(x0).square().mean().sqrt().item(),
                errk_rms=err(xk).square().mean().sqrt().item(),
                errk_max=err(xk).max().item(),
                energy_gap_rel=(ek - es) / (e0 - es) if e0 != es else 0.0,
            ))
        if step % s["substeps"] == s["substeps"] - 1:
            frames.append(state.positions.clone())
    return s, frames, residuals, samples, np.array(timings), nan_step


def run_reference(variant):
    s = build(variant, 1)
    model, control, pinned = s["model"], s["control"], s["pinned"]
    e64 = Energy64(model)
    dt = model.config.dt
    x = s["rest"].double().clone()
    v = torch.zeros_like(x)
    frames = [x.clone()]
    stats = []
    for step in range(FRAMES * s["substeps"]):
        y = x + dt * v
        y[pinned] = control.pin_targets.double()
        xs, res, iters = solve_reference(e64, y, y, ~pinned)
        v = (xs - x) / dt
        x = xs
        stats.append((res, iters))
        if step % s["substeps"] == s["substeps"] - 1:
            frames.append(x.clone())
    return s, frames, np.array(stats)


def shape_metrics(s, frames):
    pos = torch.stack([f.double() for f in frames])
    side = s["side"]
    edges = s["model"].edges
    final = pos[-1]
    ratio = (final[edges[:, 1]] - final[edges[:, 0]]).norm(dim=-1) / s["model"].rest_edge_length.double()
    all_ratio = (pos[:, edges[:, 1]] - pos[:, edges[:, 0]]).norm(dim=-1) / s["model"].rest_edge_length.double()
    return dict(
        finite=bool(torch.isfinite(pos).all()),
        final_lowest_y_over_side=final[:, 1].min().item() / side,
        final_mean_y_over_side=final[:, 1].mean().item() / side,
        final_edge_ratio_max=ratio.max().item(),
        edge_ratio_max_all_frames=all_ratio.max().item(),
    )


def to_blender(positions):
    """NeDO y-up (x, y, z) -> Blender z-up (x, -z, y), a proper rotation so winding is kept."""
    return np.stack((positions[..., 0], -positions[..., 2], positions[..., 1]), axis=-1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("nedo", "ref", "timing"))
    parser.add_argument("--variant", choices=tuple(VARIANTS), required=True)
    parser.add_argument("--iters", type=int, default=5)
    parser.add_argument("--sample-every", type=int, default=25)
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--steps", type=int, default=0)
    args = parser.parse_args()
    if args.threads:
        torch.set_num_threads(args.threads)
    OUT.mkdir(exist_ok=True)
    started = time.perf_counter()

    if args.mode == "ref":
        s, frames, stats = run_reference(args.variant)
        np.savez(OUT / f"ref_{args.variant}.npz", positions=torch.stack(frames).numpy())
        report = dict(mode="ref", variant=args.variant, n=s["n"], side=s["side"], substeps=s["substeps"],
                      ref_rel_residual_max=float(stats[:, 0].max()),
                      ref_iters_median=float(np.median(stats[:, 1])), seconds=time.perf_counter() - started,
                      **shape_metrics(s, frames))
        (OUT / f"ref_{args.variant}.json").write_text(json.dumps(report, indent=1))
        print(json.dumps(report))
        return

    if args.mode == "timing":
        steps = args.steps or 60
        s, _, _, _, t, nan_step = run_nedo(args.variant, args.iters, 0, timing_only=True, steps=10)
        s, _, _, _, t, nan_step = run_nedo(args.variant, args.iters, 0, timing_only=True, steps=steps)
        ms = 1000 * t
        report = dict(mode="timing", variant=args.variant, iters=args.iters, steps=steps,
                      torch_threads=torch.get_num_threads(), nan_step=nan_step,
                      grad_ms_median=float(np.median(ms[:, 0])), net_ms_median=float(np.median(ms[:, 1])),
                      other_ms_median=float(np.median(ms[:, 2])), iter_ms_median=float(np.median(ms.sum(1))),
                      iter_ms_p10=float(np.percentile(ms.sum(1), 10)), iter_ms_p90=float(np.percentile(ms.sum(1), 90)))
        print(json.dumps(report))
        return

    s, frames, residuals, samples, t, nan_step = run_nedo(args.variant, args.iters, args.sample_every)
    pos = torch.stack(frames).numpy().astype(np.float32)
    np.savez(OUT / f"nedo_{args.variant}_k{args.iters}.npz", positions=pos, residuals=np.array(residuals))
    r = np.array(residuals)
    rel = r / r[:, :1]
    ms = 1000 * t
    report = dict(
        mode="nedo", variant=args.variant, n=s["n"], side=s["side"], iters=args.iters, substeps=s["substeps"],
        steps_done=len(residuals), nan_step=nan_step, seconds=time.perf_counter() - started,
        rel_residual_curve_median=np.median(rel, axis=0).tolist(),
        rel_residual_final_p10_p50_p90=np.percentile(rel[:, -1], [10, 50, 90]).tolist(),
        rel_residual_final_max=float(rel[:, -1].max()),
        rel_residual_final_median_last100=float(np.median(rel[-100:, -1])),
        samples=samples,
        sample_errk_over_err0_median=float(np.median([q["errk_rms"] / q["err0_rms"] for q in samples])) if samples else None,
        sample_errk_rms_mm_median=float(np.median([1000 * q["errk_rms"] for q in samples])) if samples else None,
        sample_errk_max_mm_max=float(max(1000 * q["errk_max"] for q in samples)) if samples else None,
        sample_energy_gap_rel_median=float(np.median([q["energy_gap_rel"] for q in samples])) if samples else None,
        grad_ms_median=float(np.median(ms[:, 0])), net_ms_median=float(np.median(ms[:, 1])),
        other_ms_median=float(np.median(ms[:, 2])),
        **shape_metrics(s, frames),
    )
    (OUT / f"nedo_{args.variant}_k{args.iters}.json").write_text(json.dumps(report, indent=1))
    if args.variant == "a" and args.iters == 5:
        np.savez(OUT / "sheet_a.npz", positions=to_blender(pos).astype(np.float32),
                 triangles=s["faces"].astype(np.int32), fps=np.int32(FPS), substeps=np.int32(s["substeps"]),
                 up_axis="Z")
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}))


if __name__ == "__main__":
    main()
