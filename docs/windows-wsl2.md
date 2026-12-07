# Run the official NeDO worker on a Windows PC with an NVIDIA GPU

The official NeDO code needs Linux, CUDA and Triton. On Windows it runs inside WSL2 unmodified, and that setup gives full self-contact. Blender can stay on the Mac. You move the job folder over, run the worker, and move it back.

## Once: set up WSL2 and the environment

1. In PowerShell as administrator, run `wsl --install -d Ubuntu-24.04`, then reboot. Keep the normal Windows NVIDIA driver. Do not install a Linux NVIDIA driver inside WSL.
2. Open the Ubuntu terminal. `nvidia-smi` should list your GPU.
3. Install the tools and the official NeDO code at the commit we tested:

   ```sh
   sudo apt update && sudo apt install -y git
   curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
   git clone https://github.com/zhojyu/nedo ~/nedo && git -C ~/nedo checkout d8584335350e9171096d852378e55f47f60b82b8
   uv venv ~/nedo-env --python 3.12
   uv pip install --python ~/nedo-env/bin/python --index-url https://download.pytorch.org/whl/cu126 torch
   uv pip install --python ~/nedo-env/bin/python numpy scipy PyYAML trimesh \
     "warp-lang @ https://github.com/NVIDIA/warp/releases/download/v1.18.0/warp_lang-1.18.0%2Bcu12-py3-none-manylinux_2_28_x86_64.whl"
   ~/nedo-env/bin/python -c "import torch, triton, warp; print(torch.cuda.is_available(), triton.__version__, warp.__version__)"
   ```

   The last line should print `True`.
4. Copy this repo's `worker/` folder to `~/newton-blender/worker`. WSL can read Windows files under `/mnt/c/...`.

## Each bake

1. On the Mac, in Blender's Newton panel, set Solver to **NeDO (official code)** and Device to **CUDA**, then press **Export Job**. The status line shows the job folder.
2. Copy that `job_...` folder to the PC, for example to `C:\nedo-jobs\`.
3. In Ubuntu:

   ```sh
   NEDO_ROOT=~/nedo ~/nedo-env/bin/python ~/newton-blender/worker/run.py /mnt/c/nedo-jobs/job_...
   cat /mnt/c/nedo-jobs/job_.../progress.json
   ```

   `progress.json` should say `"status": "done"`.
4. Copy the folder back to the Mac. In Blender, press **Import Result** and choose the folder.
