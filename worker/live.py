# SPDX-License-Identifier: Apache-2.0
"""Live worker: `python worker/live.py <job_dir>`, driven by the Blender add-on over stdin and stdout.

The job gives the cloths and the collider topology. Then, per message:
    b"S" + collider vertices (float32, Blender space, all colliders concatenated)  -> advance one frame
    b"R" + collider vertices                                                      -> back to rest
    b"Q"                                                                          -> quit
Each S or R is answered with b"O" + cloth vertices (float32, all cloths concatenated), or b"E" + u32 length + text.
The worker answers b"O" once with the rest positions when it is ready.
"""

from __future__ import annotations

import os
import pathlib
import struct
import sys
import traceback

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from job import load_job

STEPPERS = {
    "nedo_metal": "backends.nedo_metal",
    "nedo_official": "backends.nedo_official",
    "newton_vbd": "backends.newton_cloth",
}


def read_exact(stream, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        chunk = stream.read(n - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return bytes(data)


def main(job_dir: pathlib.Path) -> None:
    # Libraries print to stdout, so the protocol gets its own copy of the pipe and stdout goes to stderr.
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    stdin = sys.stdin.buffer

    def send_error(text: str) -> None:
        data = text.encode()
        out.write(b"E" + struct.pack("<I", len(data)) + data)
        out.flush()

    def send_cloths(cloths) -> None:
        out.write(b"O" + np.concatenate(cloths).astype("<f4").tobytes())
        out.flush()

    try:
        job = load_job(job_dir)
        if job.settings.solver not in STEPPERS:
            raise ValueError(f"live mode supports {', '.join(STEPPERS)}, not {job.settings.solver}")
        module = __import__(STEPPERS[job.settings.solver], fromlist=["Stepper"])
        stepper = module.Stepper(job)
    except Exception:
        send_error(traceback.format_exc())
        return
    body_size = sum(c.verts.shape[1] for c in job.colliders) * 3 * 4
    body = np.concatenate([c.verts[0] for c in job.colliders]).astype(np.float32) if job.colliders else np.zeros((0, 3), np.float32)
    send_cloths(stepper.cloths())

    while True:
        try:
            command = read_exact(stdin, 1)
        except EOFError:
            break
        if command == b"Q":
            break
        try:
            new_body = np.frombuffer(read_exact(stdin, body_size), "<f4").reshape(-1, 3).copy()
            if command == b"R":
                stepper.reset()
                body = new_body
                send_cloths(stepper.cloths())
            elif command == b"S":
                cloths = stepper.step(body, new_body)
                body = new_body
                send_cloths(cloths)
            else:
                raise ValueError(f"unknown command {command!r}")
        except EOFError:
            break
        except Exception:
            send_error(traceback.format_exc())
    stepper.close()


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]))
