# Windows PC with an NVIDIA GPU

There are two ways. Try native first; if its final check fails, use WSL2.

## Native (no WSL), experimental

The official NeDO code uses Triton, which officially supports only Linux. [triton-windows](https://pypi.org/project/triton-windows/) is a community Windows build. With it, torch, Warp and Newton all have Windows CUDA builds. Whether the official NeDO code runs this way is untested. The setup ends with a check that bakes a small job with self-contact, which tells you.

1. Install [Git for Windows](https://git-scm.com/download/win) and [Blender](https://www.blender.org/download/) 4.2 or later.
2. Clone this repository, for example to `C:\newton-blender`. From that folder, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows_native.ps1
   ```

   The script installs uv if needed. It clones the official NeDO code into `.envs\nedo` and builds `.envs\windows` with torch (CUDA 12.6), triton-windows, Warp 1.18 and Newton 1.8. Then it runs `scripts/check_cuda_env.py` and enables the add-on with **Run workers in WSL** off.

Newton VBD and XPBD only need Warp, so they work natively even if the NeDO check fails.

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
   - It runs `scripts/setup_wsl.sh` inside WSL. That checks `nvidia-smi`, installs uv, clones the official NeDO code at the tested commit into `~/.newton-blender/nedo`, and builds `~/.newton-blender/env` with torch (CUDA 12.6), Triton, Warp 1.18 (CUDA) and Newton 1.8. The first run downloads several GB.
   - It links the add-on into each Blender 4.2+ found in `%APPDATA%\Blender Foundation\Blender`.
   - It enables the add-on.

   The last check prints your GPU name and bakes a small job with self-contact. If it fails, the message says which part is missing. The script turns **Run workers in WSL** on.

### Each time

In Blender, open the sidebar (N) and the Newton tab. Pick **NeDO (NVIDIA GPU)** and **CUDA**, then press **Live** or **Bake**. Newton VBD and XPBD run with CUDA in the same environment.

With **Run workers in WSL** on, which this setup does, the add-on's path preferences refer to locations inside WSL. Leave them empty to use what `setup_wsl.sh` made.

### Running the worker by hand

You can bake a job folder exported from any machine (Advanced > Export Job) like this, inside Ubuntu:

```sh
NEDO_ROOT=~/.newton-blender/nedo ~/.newton-blender/env/bin/python /mnt/c/newton-blender/worker/run.py /mnt/c/path/to/job_...
```

Then use **Import Result** in Blender.
