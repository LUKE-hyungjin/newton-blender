# NeDO-Metal backend

The `nedo_metal` solver runs NeDO with cloth self-contact on the Apple GPU. It uses [NeDO-Metal](https://github.com/eDeveloperOZ/NeDO-Metal), an Apache-2.0 port of NeDO to MLX and Metal. The backend is `worker/backends/nedo_metal.py`.

Vendored commit: `6322482fb651c9f0c5016c982587b8d3acc442a2` (2026-12-06).

## Set up the environment

You need an Apple Silicon Mac with macOS 14 or later, and [uv](https://docs.astral.sh/uv/).

1. Clone NeDO-Metal at the vendored commit. The folder is gitignored.

	```sh
	git clone https://github.com/eDeveloperOZ/NeDO-Metal spikes/nedo_metal/vendor
	git -C spikes/nedo_metal/vendor checkout 6322482fb651c9f0c5016c982587b8d3acc442a2
	```

2. Create its Python 3.12 environment. The `intersections` extra installs libigl for `audit.py`.

	```sh
	cd spikes/nedo_metal/vendor
	uv sync --locked --python 3.12 --extra garments --extra intersections
	```

3. Use `spikes/nedo_metal/vendor/.venv/bin/python` as the worker Python. In the add-on, set it as **Python for NeDO-Metal**. For the demo, set it as `NEWTON_PYTHON`.

## Patches

The vendored code needs no patch, so there is no `nedo_metal.patch`. NeDO-Metal checks the SHA-256 digests of the authors' scene files only in `two_layers/scene.py:load_sequence`. The backend builds a `two_layers.scene.Sequence` from the job in memory and runs the step loop of `two_layers/run.py` itself, so it never calls `load_sequence`.

NeDO-Metal hard-codes these values, and the backend keeps them:

- A 300 Hz step. The backend maps each 60 fps frame to 5 steps, the same as `nedo_official`.
- Gravity of 9.81 m/s² along -Y. The backend rejects any other job gravity.
- Body contact thickness 5 mm, cloth contact distance 2 mm, and pair search radius 7 mm.

The backend adds two behaviors that NeDO-Metal's garment loop does not have:

- Static pins. The backend passes the pin mask to the network and zeroes the update at pinned vertices. In a 30-frame test, two pinned corners moved 0.0 m.
- One body. The backend concatenates all colliders into one body mesh.

## Limits

- The backend runs only on Metal and needs at least one collider.
- Cloth self-contact is always on. The job's `self_contact` setting has no effect.
- Body contact acts on cloth vertices only. A sharp collider feature can pass between cloth vertices and cut through a cloth triangle.

## Results on the Suzanne demo

Measured on 2026-12-07 on an M3 Pro (36 GB, macOS 26.5.2). The scene has 3 cloths of 1,764 vertices each, Suzanne's remeshed collider with 7,420 triangles, and a ground box. The solver ran 10 iterations per step for 240 frames.

| Measure | Value |
| --- | --- |
| Bake time | 80 ms per frame, one run, including about 2 s of setup |
| Pairs within one cloth | 0 in 13 audited frames |
| Pairs between cloths | 0 in 13 audited frames |
| Cloth vertices inside a collider | 0. Minimum clearance to Suzanne is 4.0 mm |
| Cloth-body triangle pairs | 196 to 435 per audited frame after the cloth lands |

The cloth-body pairs come from Suzanne's features cutting between cloth vertices that are 2.5 cm apart. The official NeDO code on the CPU, without self-contact, gives 2,083 to 3,908 pairs on the same scene at frames 15 to 60.

To reproduce the bake and the audit, run these commands from the repository root:

```sh
NEWTON_PYTHON=$PWD/spikes/nedo_metal/vendor/.venv/bin/python <Blender> -b --factory-startup --python demo/suzanne_drape.py -- nedo_metal metal out/demo/nedo_metal.blend 240
spikes/nedo_metal/vendor/.venv/bin/python spikes/nedo_metal/audit.py out/demo/newton_cache/<job> 20
```
