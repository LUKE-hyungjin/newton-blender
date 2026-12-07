# SPDX-License-Identifier: Apache-2.0
"""Rerun the whole comparison: bake every scene with every contender, audit, render, write results.json.

From the repository root, with the Python that has libigl (see spikes/nedo_metal/README.md):

    spikes/nedo_metal/vendor/.venv/bin/python bench/compare_blender_cloth/run.py [--scenes A,B] [--contenders nedo_metal] [--resume | --skip-bake]

BLENDER sets the Blender binary. Bakes run one at a time, in passes over the contenders. The first pass ("cold")
runs each add-on solver in an empty Warp kernel cache, as a warm-up. Blender Cloth compiles nothing, so its cold
run is already one of its two timed runs. The add-on solvers are timed on the two warm passes, which go in
opposite contender orders so drift favors no one.
Runs, logs and renders go to out/compare_blender_cloth/; results.json goes next to this file.
"""

import argparse
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "out" / "compare_blender_cloth"
BLENDER = os.environ.get("BLENDER", "/Applications/Blender-5.3.app/Contents/MacOS/Blender")
SCENES = ("A", "B", "C")
CONTENDERS = ("blender_q5", "blender_q5_self5mm", "blender_q10", "nedo_metal", "newton_vbd")

sys.path.insert(0, str(HERE))
import audit  # noqa: E402


def timed(contender):
    """The two runs a contender is timed on."""
    return ("cold", "warm1") if contender.startswith("blender") else ("warm1", "warm2")


def rel(path):
    return str(pathlib.Path(path).relative_to(ROOT))


def blender(log, *args, env=None):
    with open(log, "w") as f:
        subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(HERE / "scene.py"), "--", *map(str, args)], stdout=f, stderr=subprocess.STDOUT, env=env, check=True)


def bake_all(scenes, contenders, resume):
    for scene in scenes:
        for name, order in (("cold", contenders), ("warm1", contenders), ("warm2", contenders[::-1])):
            for contender in order:
                cache = OUT / "warp_cache" / scene / contender
                run_dir = OUT / scene / contender / name
                if name not in ("cold", *timed(contender)) or (resume and (run_dir / "run.json").exists()):
                    continue
                if name == "cold":
                    shutil.rmtree(cache, ignore_errors=True)
                shutil.rmtree(run_dir, ignore_errors=True)
                run_dir.mkdir(parents=True)
                started = time.time()
                blender(run_dir / "blender.log", "bake", scene, contender, run_dir, env={**os.environ, "WARP_CACHE_PATH": str(cache)})
                info = json.loads((run_dir / "run.json").read_text())
                print(f"{scene} {contender:12s} {name:5s} ok={info['ok']} bake {info['wall_s']:.1f} s (process {time.time() - started:.0f} s)", flush=True)


def load_run(scene, contender, name):
    run_dir = OUT / scene / contender / name
    info = json.loads((run_dir / "run.json").read_text())
    return run_dir, info


def last_positions(run_dir, info):
    job = run_dir / info["job_dir"]
    return np.concatenate([np.load(p)[-1] for p in sorted(job.glob("result_*.npy"))])


def evaluate(scene, contenders):
    refs = OUT / scene / "refs.npz"
    blender(OUT / scene / "refs.log", "refs", scene, refs)
    out = {}
    for contender in contenders:
        first, second = timed(contender)
        runs = {name: load_run(scene, contender, name) for name in ("cold", first, second)}
        info = runs[first][1]
        # Some solvers are not bit-for-bit repeatable, so both timed runs are audited.
        audits = {name: audit.score(runs[name][0] / runs[name][1]["job_dir"], refs, stride=10) for name in (first, second)}
        drift = np.abs(last_positions(*runs[first]) - last_positions(*runs[second])).max()
        timing = {}
        for name, (_, i) in runs.items():
            keys = ("ok", "wall_s", "cpu_s", "worker_cpu_s", "worker_ms_per_frame", "first_frame_s", "steady_ms_per_frame")
            timing[name] = {k: i[k] for k in keys if k in i}
        out[contender] = {
            "settings": info["settings"],
            "timing": timing,
            "timed_runs": [first, second],
            "timed_runs_last_frame_max_diff_m": float(drift),
            "audits": audits,
        }
    return out


def render(scene, contenders, frames):
    shots = OUT / scene / "render"
    picks = [f"{c}={OUT / scene / c / timed(c)[0]}" for c in contenders]
    blender(OUT / scene / "render.log", "render", scene, shots, ",".join(map(str, frames)), *picks)
    inputs, rows = [], []
    for r, f in enumerate(frames):
        for c in contenders:
            inputs += ["-i", str(shots / f"{c}_f{f:03d}.png")]
        n = len(contenders)
        rows.append("".join(f"[{r * n + k}]" for k in range(n)) + f"hstack=inputs={n}[row{r}]")
    graph = ";".join(rows) + ";" + "".join(f"[row{r}]" for r in range(len(frames))) + f"vstack=inputs={len(frames)}"
    png = OUT / f"side_by_side_{scene}.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, str(png)], check=True)
    return rel(png)


def command(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def environment():
    newton_py, nedo_py = ROOT / ".envs/newton/bin/python", ROOT / ".envs/nedo-metal/.venv/bin/python"
    gpu = [line.split(":")[1].strip() for line in command("system_profiler", "SPDisplaysDataType").splitlines() if "Total Number of Cores" in line]
    return {
        "chip": command("sysctl", "-n", "machdep.cpu.brand_string"),
        "cpu_cores": int(command("sysctl", "-n", "hw.ncpu") or 0),
        "gpu_cores": int(gpu[0]) if gpu else None,
        "memory_gb": round(int(command("sysctl", "-n", "hw.memsize") or 0) / 2**30),
        "macos": command("sw_vers", "-productVersion"),
        "load_average": command("sysctl", "-n", "vm.loadavg"),
        "blender": command(BLENDER, "-b", "--factory-startup", "--version").splitlines()[0] if os.path.exists(BLENDER) else "",
        "newton_env": command(str(newton_py), "-c", "import warp, newton, warp_metal; print('newton', newton.__version__, 'warp', warp.__version__, 'warp-metal 1.17.0.3')"),
        "nedo_metal_env": command(str(nedo_py), "-c", "import mlx.core as mx, warp; print('mlx', mx.__version__, 'warp', warp.__version__)"),
        "nedo_metal_commit": command("git", "-C", str(ROOT / ".envs/nedo-metal"), "rev-parse", "HEAD"),
        "addon_commit": command("git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"),
        "python": platform.python_version(),
    }


def table(results):
    lines = []
    for scene, data in results["scenes"].items():
        frames, n = data["frames"], data["audited_frames"]
        lines += [f"\n### Scene {scene}: {data['description']}\n", "| Contender | Cold bake (s) | Timed bakes (s) | ms/frame | Steady ms/frame | Time to first frame (s) | CPU cores busy |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for c, r in data["contenders"].items():
            t, runs = r["timing"], r["timed_runs"]
            warm = [t[p]["wall_s"] for p in runs]
            steady = [t[p].get("steady_ms_per_frame", t[p]["wall_s"] / frames * 1e3) for p in runs]
            first = [t[p].get("first_frame_s") for p in runs]
            cpu = t[runs[0]].get("cpu_s", t[runs[0]].get("worker_cpu_s")) / t[runs[0]]["wall_s"]
            lines.append(
                f"| {c} | {t['cold']['wall_s']:.1f} | {warm[0]:.1f}, {warm[1]:.1f} | {np.mean(warm) / frames * 1e3:.0f} | "
                f"{min(steady):.0f} to {max(steady):.0f} | {'-' if first[0] is None else f'{min(first):.1f} to {max(first):.1f}'} | {cpu:.1f} |"
            )
        lines += [
            "",
            f"Penetrations are the max per audited frame, with the number of frames that have any (of {n}) in parentheses. Two values are the two timed runs, where they differ.",
            "",
            "| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max | Farthest vertex (m) | End clearance to body (mm) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for c, r in data["contenders"].items():
            runs = [r["audits"][p] for p in r["timed_runs"]]

            def cell(text_of):
                return ", ".join(dict.fromkeys(text_of(a) for a in runs))

            cells = [cell(lambda a, m=m: f"{a['summary'][m]['max']} ({a['summary'][m]['frames_with_any']})") for m in audit.METRICS]
            cells += [cell(lambda a: f"{a['stretch_last_frame']['p99']:.3f}"), cell(lambda a: f"{a['stretch_last_frame']['max']:.3f}")]
            cells += [cell(lambda a: f"{a['last_frame_max_radius_m']:.2f}"), cell(lambda a: f"{a['per_frame'][-1]['min_signed_dist_m'][0] * 1e3:.0f}")]
            lines.append(f"| {c} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


DESCRIPTIONS = {
    "A": "one 1 m sheet, 2,500 vertices, onto a UV sphere on a floor, 120 frames at 60 fps",
    "B": "three 1 m sheets, 1,764 vertices each, 40 mm apart, onto Suzanne, who turns 75 degrees, 180 frames at 60 fps",
    "C": "scene A at 10,000 vertices, 120 frames at 60 fps",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenes", default=",".join(SCENES))
    parser.add_argument("--contenders", default=",".join(CONTENDERS))
    parser.add_argument("--skip-bake", action="store_true", help="Audit and render the runs already in out/")
    parser.add_argument("--resume", action="store_true", help="Keep finished runs and bake only the missing ones")
    args = parser.parse_args()
    scenes, contenders = args.scenes.split(","), args.contenders.split(",")
    OUT.mkdir(parents=True, exist_ok=True)
    env_before = environment()
    if not args.skip_bake:
        bake_all(scenes, contenders, args.resume)
    results = {"date": time.strftime("%Y-%m-%d"), "environment": env_before, "load_average_after": command("sysctl", "-n", "vm.loadavg"), "scenes": {}}
    for scene in scenes:
        data = evaluate(scene, contenders)
        frames = json.loads((OUT / scene / contenders[0] / "warm1" / "run.json").read_text())["frames"]
        any_run = next(iter(next(iter(data.values()))["audits"].values()))
        results["scenes"][scene] = {
            "description": DESCRIPTIONS[scene],
            "frames": frames,
            "audited_frames": any_run["audited_frames"],
            "collider_names": any_run["collider_names"],
            "side_by_side": render(scene, contenders, (frames // 2, frames)),
            "contenders": data,
        }
    (HERE / "results.json").write_text(json.dumps(results, indent=1))
    tables = table(results)
    (OUT / "tables.md").write_text(tables)
    print(tables)


if __name__ == "__main__":
    main()
