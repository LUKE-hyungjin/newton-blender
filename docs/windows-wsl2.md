# Windows PC with an NVIDIA GPU

There are two ways, both tested on the same PC (RTX A4000, driver 553). Native is the simpler one. WSL2 runs the official NeDO code on Linux exactly as its authors do, and is the fallback if native's final check fails.

## Native (no WSL)

The official NeDO code uses Triton, which officially supports only Linux. [triton-windows](https://pypi.org/project/triton-windows/) is a community Windows build. With it, torch, Warp and Newton all have Windows CUDA builds. This was tested on an RTX A4000 with driver 553. The setup ends with a check that bakes a small job with self-contact and prints the error if it fails.

1. Install [Git for Windows](https://git-scm.com/download/win) and [Blender](https://www.blender.org/download/) 4.2 or later.
2. Clone this repository, for example to `C:\newton-blender`. From that folder, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows_native.ps1
   ```

   The script installs uv if needed. It clones the official NeDO code into `.envs\nedo` and builds `.envs\windows` with torch (CUDA 12.6), triton-windows, Warp 1.18 (its CUDA 12 build, which works with older drivers) and Newton 1.8. Then it runs `scripts/check_cuda_env.py`, installs the add-on into each Blender 4.2+ it finds in `Program Files` (or the one `$env:BLENDER` names), and leaves **Run workers in WSL** off.

Newton VBD only needs Warp, so it works natively even if the NeDO check fails.

## WSL2

Blender runs on Windows as usual, and the solvers run inside WSL2 (Linux on Windows). The official NeDO code needs Linux, CUDA and Triton, and it works in WSL2 unmodified, with full cloth self-contact. When you press Bake or Live, the add-on starts the solver with `wsl.exe`. Both sides share your files: `C:\` appears as `/mnt/c` inside WSL, so nothing has to be copied.

### Once

1. In PowerShell as administrator, run `wsl --install -d Ubuntu-24.04`. Reboot, then open Ubuntu once to create a user. Keep the normal Windows NVIDIA driver. Do not install a Linux NVIDIA driver inside WSL.
2. Install [Git for Windows](https://git-scm.com/download/win) and [Blender](https://www.blender.org/download/) 4.2 or later.
3. Clone this repository, for example to `C:\newton-blender`. From that folder, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
   ```

   The script runs these steps:
   - It installs git, gcc and the Python headers in the WSL distribution as root, so no sudo password is asked. Triton compiles its kernels with gcc, and a fresh Ubuntu has neither gcc nor the headers.
   - It runs `scripts/setup_wsl.sh` inside WSL. That checks `nvidia-smi`, installs uv, clones the official NeDO code at the tested commit into `~/.newton-blender/nedo`, and builds `~/.newton-blender/env` with torch (CUDA 12.6), Triton, Warp 1.18 (CUDA) and Newton 1.8. The first run downloads several GB.
   - It installs and enables the add-on in each Blender 4.2+ found in `Program Files` (or the one `$env:BLENDER` names).

   The last check prints your GPU name and bakes a small job with self-contact. If it fails, the message says which part is missing. The script turns **Run workers in WSL** on.

   The script uses the first WSL distribution that has bash and saves its name as the add-on's **WSL distribution**. The default distribution doesn't matter: Docker Desktop makes its own `docker-desktop` distribution, which has no bash, and it is often the default. To pick one yourself, add `-Distro Ubuntu-24.04`.

### Each time

In Blender, open the sidebar (N) and the Newton tab. Pick **NeDO** and **CUDA**, then press **Live** or **Bake**. Newton VBD runs with CUDA in the same environment.

With **Run workers in WSL** on, which this setup does, the add-on's path preferences refer to locations inside WSL. Leave them empty to use what `setup_wsl.sh` made.

### Running the worker by hand

You can bake a job folder exported from any machine (Properties > Scene > Newton World > Run Elsewhere > Export Job, with Device set to CUDA) like this, inside Ubuntu:

```sh
NEDO_ROOT=~/.newton-blender/nedo ~/.newton-blender/env/bin/python /mnt/c/newton-blender/worker/run.py /mnt/c/path/to/job_...
```

Then use **Import Result** in Blender.
