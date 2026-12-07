# SPDX-License-Identifier: Apache-2.0
"""Rerun the whole comparison: bake every scene with every contender, audit, render, write results.json.

From the repository root, with the Python that has libigl (see spikes/nedo_metal/README.md):

    spikes/nedo_metal/vendor/.venv/bin/python bench/compare_blender_cloth/run.py [--scenes A,B] [--contenders nedo_metal] [--resume | --skip-bake]

BLENDER sets the Blender binary. Bakes run one at a time. Each (scene, contender) gets a cold run in an empty Warp
kernel cache, then two warm runs; the warm passes go in opposite contender orders so drift favors no one.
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
CONTENDERS = ("blender_q5", "blender_q10", "nedo_metal", "newton_vbd")
PASSES = ("cold", "warm1", "warm2")

sys.path.insert(0, str(HERE))
import audit  # noqa: E402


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
                if resume and (run_dir / "run.json").exists():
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
        runs = {name: load_run(scene, contender, name) for name in PASSES}
        run_dir, info = runs["warm1"]
        scored = audit.score(run_dir / info["job_dir"], refs, stride=10)
        drift = np.abs(last_positions(*runs["warm1"]) - last_positions(*runs["warm2"])).max()
        timing = {}
        for name, (_, i) in runs.items():
            keys = ("ok", "wall_s", "cpu_s", "worker_cpu_s", "worker_ms_per_frame", "first_frame_s", "steady_ms_per_frame")
            timing[name] = {k: i[k] for k in keys if k in i}
        out[contender] = {
            "settings": info["settings"],
            "timing": timing,
            "audited_run": "warm1",
            "warm_runs_last_frame_max_diff_m": float(drift),
            **scored,
        }
    return out


def render(scene, contenders, frames):
    shots = OUT / scene / "render"
    picks = [f"{c}={OUT / scene / c / 'warm1'}" for c in contenders]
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
        lines += [f"\n### Scene {scene}: {data['description']}\n", "| Contender | Cold bake (s) | Warm bakes (s) | Warm ms/frame | Steady ms/frame | First frame (s) | CPU cores busy |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for c, r in data["contenders"].items():
            t = r["timing"]
            warm = [t["warm1"]["wall_s"], t["warm2"]["wall_s"]]
            steady = [t[p].get("steady_ms_per_frame", t[p]["wall_s"] / frames * 1e3) for p in ("warm1", "warm2")]
            first = [t[p].get("first_frame_s") for p in ("warm1", "warm2")]
            cpu = t["warm1"].get("cpu_s", t["warm1"].get("worker_cpu_s")) / t["warm1"]["wall_s"]
            lines.append(
                f"| {c} | {t['cold']['wall_s']:.1f} | {warm[0]:.1f}, {warm[1]:.1f} | {np.mean(warm) / frames * 1e3:.0f} | "
                f"{min(steady):.0f} to {max(steady):.0f} | {'-' if first[0] is None else f'{min(first):.1f} to {max(first):.1f}'} | {cpu:.1f} |"
            )
        lines += ["", f"Penetrations, max per audited frame (frames with any, of {n}):", "", "| Contender | Self pairs | Layer pairs | Collider pairs | Verts inside collider | Stretch p99 | Stretch max |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for c, r in data["contenders"].items():
            s = r["summary"]
            cells = " | ".join(f"{s[m]['max']} ({s[m]['frames_with_any']})" for m in audit.METRICS)
            lines.append(f"| {c} | {cells} | {r['stretch_last_frame']['p99']:.3f} | {r['stretch_last_frame']['max']:.3f} |")
    return "\n".join(lines)


DESCRIPTIONS = {
    "A": "one 1 m sheet, 2,500 vertices, onto a UV sphere on a floor, 120 frames at 60 fps",
    "B": "three 1 m sheets, 1,764 vertices each, 12 mm apart, onto Suzanne, who turns 75 degrees, 180 frames at 60 fps",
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
        any_run = next(iter(data.values()))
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
