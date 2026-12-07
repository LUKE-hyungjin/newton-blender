#!/bin/bash
# Run inside WSL2 (Ubuntu) on a Windows PC with an NVIDIA GPU. scripts/setup_windows.ps1 calls it.
# Makes ~/.newton-blender/env (torch with CUDA, Triton, Warp CUDA, Newton) and ~/.newton-blender/nedo (official NeDO).
set -euo pipefail

NEDO_REPO=https://github.com/zhojyu/nedo
NEDO_COMMIT=d8584335350e9171096d852378e55f47f60b82b8
WARP_WHEEL="https://github.com/NVIDIA/warp/releases/download/v1.18.0/warp_lang-1.18.0%2Bcu12-py3-none-manylinux_2_28_x86_64.whl"
HOME_DIR="$HOME/.newton-blender"

command -v nvidia-smi >/dev/null || { echo "nvidia-smi not found. Install the NVIDIA driver on Windows (not inside WSL)."; exit 1; }
nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
command -v git >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq git; }
if ! command -v uv >/dev/null; then
	curl -LsSf https://astral.sh/uv/install.sh | sh
	export PATH="$HOME/.local/bin:$PATH"
fi
mkdir -p "$HOME_DIR"

echo "==> Official NeDO at $NEDO_COMMIT"
[ -d "$HOME_DIR/nedo/.git" ] || git clone --quiet "$NEDO_REPO" "$HOME_DIR/nedo"
git -C "$HOME_DIR/nedo" fetch --quiet origin
git -C "$HOME_DIR/nedo" checkout --quiet "$NEDO_COMMIT"

echo "==> Python environment (torch CUDA, Warp CUDA, Newton)"
[ -x "$HOME_DIR/env/bin/python" ] || uv venv --quiet --python 3.12 "$HOME_DIR/env"
PY="$HOME_DIR/env/bin/python"
uv pip install --quiet --python "$PY" --index-url https://download.pytorch.org/whl/cu126 torch
uv pip install --quiet --python "$PY" numpy scipy PyYAML trimesh "newton==1.8.0" "warp-lang @ $WARP_WHEEL"

echo "==> Checking"
"$PY" - <<'PY'
import torch, triton, warp as wp, newton
wp.init()
assert torch.cuda.is_available(), "torch cannot see the GPU"
print("  torch", torch.__version__, "CUDA ok:", torch.cuda.get_device_name(0))
print("  triton", triton.__version__, "| warp", wp.__version__, [str(d) for d in wp.get_devices()], "| newton", newton.__version__)
PY
echo "Done."
