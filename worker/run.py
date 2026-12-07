# SPDX-License-Identifier: Apache-2.0
"""Simulation worker: `python worker/run.py <job_dir>`.

Runs outside Blender in its own Python environment, so torch, CUDA and Triton never have to live in Blender's Python.
"""

from __future__ import annotations

import pathlib
import sys
import time
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from job import load_job, save_result, write_progress


class Progress:
    def __init__(self, job_dir: pathlib.Path, frames: int):
        self.job_dir, self.frames = job_dir, frames
        self.started = time.perf_counter()

    def __call__(self, frame: int) -> None:
        elapsed_ms = (time.perf_counter() - self.started) * 1e3
        write_progress(self.job_dir, frame, self.frames, elapsed_ms / max(frame, 1), "running")


def main(job_dir: pathlib.Path) -> int:
    job = load_job(job_dir)
    progress = Progress(job_dir, job.settings.frames)
    write_progress(job_dir, 0, job.settings.frames, 0.0, "starting")
    try:
        if job.settings.solver in ("newton_vbd", "newton_xpbd"):
            from backends import newton_cloth as backend
        elif job.settings.solver == "nedo_official":
            from backends import nedo_official as backend
        elif job.settings.solver == "nedo_metal":
            from backends import nedo_metal as backend
        else:
            raise NotImplementedError(f"solver {job.settings.solver!r} is not available yet")
        results = backend.run(job, progress)
        for i, positions in enumerate(results):
            save_result(job_dir, i, positions)
    except Exception:
        write_progress(job_dir, 0, job.settings.frames, 0.0, "failed", traceback.format_exc())
        return 1
    ms = (time.perf_counter() - progress.started) * 1e3 / job.settings.frames
    write_progress(job_dir, job.settings.frames, job.settings.frames, ms, "done")
    return 0


if __name__ == "__main__":
    sys.exit(main(pathlib.Path(sys.argv[1])))
