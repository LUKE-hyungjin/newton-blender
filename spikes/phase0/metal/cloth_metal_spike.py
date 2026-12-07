"""Phase 0 spike: Newton 1.8 cloth on innate-inc/warp-metal (metal:0) vs cpu. Throwaway.

Run: .venv/bin/python -I cloth_metal_spike.py [--repeats 5] [--scenes pinned sphere] [--solvers vbd vbd_sc xpbd]
"""

import argparse
import json
import pathlib
import time
import traceback

import numpy as np
import warp as wp

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
wp.config.kernel_cache_dir = str(OUT / "kernel_cache")
wp.config.quiet = True

import newton  # noqa: E402

FPS = 60
FRAMES = 60
SUBSTEPS = 10
ITERATIONS = 10
CELLS = 63  # 64 x 64 vertices
SIZE = 1.0
TOTAL_MASS = 0.2  # kg for 1 m^2


def build(scene, solver_name, device):
    builder = newton.ModelBuilder()
    cell = SIZE / CELLS
    nv = CELLS + 1
    common = dict(
        pos=wp.vec3(-0.5 * SIZE, -0.5 * SIZE, 1.0),
        rot=wp.quat_identity(),
        vel=wp.vec3(0.0, 0.0, 0.0),
        dim_x=CELLS,
        dim_y=CELLS,
        cell_x=cell,
        cell_y=cell,
        # XPBD sums spring deltas Jacobi-style without averaging, so it diverges at a realistic
        # 0.2 kg/m^2 (on cpu too); use Newton's example mass scale for it.
        mass=(200.0 if solver_name == "xpbd" else TOTAL_MASS) / (nv * nv),
        particle_radius=0.005,
        edge_ke=1.0e-3,
        edge_kd=0.0,
    )
    if solver_name == "xpbd":
        builder.add_cloth_grid(**common, add_springs=True, spring_ke=1.0e3, spring_kd=1.0e0)
    else:
        builder.add_cloth_grid(**common, tri_ke=1.0e3, tri_ka=1.0e3, tri_kd=1.0e-4)

    if scene == "pinned":
        for i in (nv * (nv - 1), nv * nv - 1):  # the two corners of the far edge
            builder.particle_mass[i] = 0.0
            builder.particle_flags[i] = builder.particle_flags[i] & ~newton.ParticleFlags.ACTIVE
    else:
        builder.add_shape_sphere(-1, xform=wp.transform(wp.vec3(0.0, 0.0, 0.5), wp.quat_identity()), radius=0.25)

    if solver_name.startswith("vbd"):
        builder.color(include_bending=True)

    model = builder.finalize(device=device)
    model.soft_contact_ke = 1.0e2
    model.soft_contact_kd = 1.0e-2
    model.soft_contact_mu = 0.5

    if solver_name == "xpbd":
        solver = newton.solvers.SolverXPBD(model, iterations=ITERATIONS)
    elif solver_name == "vbd":
        solver = newton.solvers.SolverVBD(model, iterations=ITERATIONS)
    elif solver_name == "vbd_sc":
        solver = newton.solvers.SolverVBD(
            model,
            iterations=ITERATIONS,
            particle_enable_self_contact=True,
            particle_self_contact_margin=0.01,
            particle_self_contact_gap=0.005,
        )
    else:
        raise ValueError(solver_name)
    return model, solver


def run(scene, solver_name, device, graph):
    """One 60-frame sim from rest. Returns final positions, per-frame ms, setup s."""
    t0 = time.perf_counter()
    with wp.ScopedDevice(device):
        model, solver = build(scene, solver_name, device)
        s0, s1 = model.state(), model.state()
        control = model.control()
        pipeline = newton.CollisionPipeline(model)
        contacts = pipeline.contacts()
        dt = 1.0 / FPS / SUBSTEPS

        def frame():
            nonlocal s0, s1
            for _ in range(SUBSTEPS):
                s0.clear_forces()
                pipeline.collide(s0, contacts)
                solver.step(s0, s1, control, contacts, dt)
                s0, s1 = s1, s0

        g = None
        if graph:
            with wp.ScopedCapture(device=device) as cap:
                frame()
            g = cap.graph
        wp.synchronize_device(device)
        setup_s = time.perf_counter() - t0

        q0 = s0.particle_q.numpy().copy()
        ms = []
        for _ in range(FRAMES):
            t = time.perf_counter()
            if g is not None:
                wp.capture_launch(g)
            else:
                frame()
            wp.synchronize_device(device)
            ms.append((time.perf_counter() - t) * 1e3)
        q = s0.particle_q.numpy().copy()
    return q0, q, ms, setup_s


def short_err(e):
    tb = traceback.format_exc().strip().splitlines()
    return {"type": type(e).__name__, "msg": str(e)[:2000], "tail": tb[-25:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--scenes", nargs="+", default=["pinned", "sphere"])
    ap.add_argument("--solvers", nargs="+", default=["vbd", "vbd_sc", "xpbd"])
    ap.add_argument("--sides", nargs="+", default=["cpu", "metal:0/eager", "metal:0/graph"])
    args = ap.parse_args()

    wp.init()
    import warp_metal

    print("warp", wp.__version__, "newton", newton.__version__, "warp_metal", warp_metal.status(), warp_metal.FORK_COMMIT)
    sides = [(s.split("/")[0], s.endswith("/graph")) for s in args.sides]
    results = []
    for scene in args.scenes:
        for solver_name in args.solvers:
            key = f"{scene}/{solver_name}"
            rec = {"key": key, "sides": {}}
            # warmup run per side: compiles kernels, gives the reference final positions
            ref = {}
            for dev, graph in sides:
                name = f"{dev}/{'graph' if graph else 'eager'}"
                try:
                    t = time.perf_counter()
                    q0, q, ms, setup_s = run(scene, solver_name, dev, graph)
                    ref[name] = q
                    rec["sides"][name] = {
                        "ok": True,
                        "first_run_wall_s": time.perf_counter() - t,
                        "nan": bool(np.isnan(q).any()),
                        "z_min": float(q[:, 2].min()),
                        "z_mean": float(q[:, 2].mean()),
                        "disp_max": float(np.abs(q - q0).max()),
                        "runs": [],
                        "run_to_run_maxdiff": [],
                    }
                except Exception as e:  # noqa: BLE001
                    rec["sides"][name] = {"ok": False, "error": short_err(e)}
                    print(f"FAIL {key} {name}: {type(e).__name__}: {str(e)[:300]}")
            # timed repeats, interleaved across sides
            for _ in range(args.repeats):
                for dev, graph in sides:
                    name = f"{dev}/{'graph' if graph else 'eager'}"
                    side = rec["sides"][name]
                    if not side["ok"]:
                        continue
                    _, q, ms, _ = run(scene, solver_name, dev, graph)
                    side["runs"].append(ms)
                    side["run_to_run_maxdiff"].append(float(np.abs(q - ref[name]).max()))
            if "cpu/eager" in ref:
                for name, q in ref.items():
                    if name != "cpu/eager":
                        rec["sides"][name]["maxdiff_vs_cpu"] = float(np.abs(q - ref["cpu/eager"]).max())
            for name, side in rec["sides"].items():
                if side["ok"] and side["runs"]:
                    per_run_mean = [float(np.mean(r)) for r in side["runs"]]
                    allf = np.concatenate(side["runs"])
                    side["ms_per_frame_median_all"] = float(np.median(allf))
                    side["ms_per_frame_run_means"] = per_run_mean
                    side["ms_per_frame_p10_p90"] = [float(np.percentile(allf, 10)), float(np.percentile(allf, 90))]
                    del side["runs"]
                print(key, name, json.dumps({k: v for k, v in side.items() if k != "error"}, default=str))
            results.append(rec)
    (OUT / "results.json").write_text(json.dumps(results, indent=1, default=str))
    print("wrote", OUT / "results.json")


if __name__ == "__main__":
    main()
