"""Print the spike's result table from out/*.json and out/*.npz."""
import json
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent / "out"
SIDES = {"a": 1.0, "b": 1.0, "c01": 0.1, "c5": 5.0}
GRID = {"a": 50, "b": 100, "c01": 50, "c5": 50}


def grid_edges(n):
    """Edges of spike.sheet(n, side) and which ones touch a pin vertex (0 and (n-1)*n)."""
    a = np.arange(n * n).reshape(n, n)[:-1, :-1].ravel()
    b = a + n
    faces = np.stack((np.stack((a, b + 1, b), 1), np.stack((a, a + 1, b + 1), 1)), 1).reshape(-1, 3)
    e = np.sort(np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]])), axis=1)
    e = np.unique(e, axis=0)
    pins = np.array([0, (n - 1) * n])
    return e, np.isin(e, pins).any(1)


def stretch(pos, n):
    e, at_pin = grid_edges(n)
    lengths = np.linalg.norm(pos[:, e[:, 1]] - pos[:, e[:, 0]], axis=-1)
    ratio = lengths / lengths[0]
    body = ratio[:, ~at_pin]
    return body.max(), np.percentile(body[-1], 99), ratio[:, at_pin].max()


def load(name):
    path = OUT / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def main():
    for v, side in SIDES.items():
        ref = load(f"ref_{v}")
        ref_pos = np.load(OUT / f"ref_{v}.npz")["positions"] if ref else None
        print(f"== variant {v}  side {side} m")
        if ref:
            body_max, body_p99, pin_max = stretch(ref_pos, GRID[v])
            print(f"  ref: finite={ref['finite']} lowest_y/side={ref['final_lowest_y_over_side']:.3f} "
                  f"stretch body max {body_max:.2f} final p99 {body_p99:.3f}, pin edges max {pin_max:.1f} "
                  f"newton_iters_median={ref['ref_iters_median']:.0f} "
                  f"worst_rel_res={ref['ref_rel_residual_max']:.1e} ({ref['seconds']:.0f}s)")
        for k in (5, 20):
            r = load(f"nedo_{v}_k{k}")
            if not r:
                print(f"  K={k}: missing")
                continue
            curve = " ".join(f"{c:.3f}" for c in r["rel_residual_curve_median"])
            p10, p50, p90 = r["rel_residual_final_p10_p50_p90"]
            print(f"  K={k}: steps={r['steps_done']} nan_step={r['nan_step']} finite={r['finite']}")
            print(f"    rel residual |g_K|/|g_0| median {p50:.3f} (p10 {p10:.3f}, p90 {p90:.3f}, max {r['rel_residual_final_max']:.2f}); "
                  f"last 100 steps median {r['rel_residual_final_median_last100']:.3f}")
            print(f"    median curve k=0..K: {curve}")
            if r["sample_errk_over_err0_median"] is not None:
                print(f"    vs per-step Newton optimum ({len(r['samples'])} samples): |x_K-x*|/|x_0-x*| median "
                      f"{r['sample_errk_over_err0_median']:.3f}, rms {r['sample_errk_rms_mm_median']:.4f} mm, "
                      f"worst vertex {r['sample_errk_max_mm_max']:.3f} mm, energy gap median {r['sample_energy_gap_rel_median']:.3f}")
            pos = np.load(OUT / f"nedo_{v}_k{k}.npz")["positions"]
            body_max, body_p99, pin_max = stretch(pos, GRID[v])
            line = (f"    shape: lowest_y/side={r['final_lowest_y_over_side']:.3f} stretch body max {body_max:.2f} "
                    f"final p99 {body_p99:.3f}, pin edges max {pin_max:.1f}")
            if ref_pos is not None:
                f = min(len(pos), len(ref_pos))
                rms = np.sqrt(((pos[:f] - ref_pos[:f]) ** 2).sum(-1).mean(-1)) / side
                line += (f" | vs ref trajectory: rms/side frame60 {rms[min(60, f - 1)]:.4f} final {rms[f - 1]:.4f} "
                         f"max {rms.max():.4f}; lowest_y diff/side {r['final_lowest_y_over_side'] - ref['final_lowest_y_over_side']:+.4f}")
            print(line)


if __name__ == "__main__":
    main()
