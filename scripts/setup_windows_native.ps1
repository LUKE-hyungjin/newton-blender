# Set up newton-blender on a Windows PC with an NVIDIA GPU, without WSL.
# Runs the official NeDO code natively, using triton-windows (a community Windows build of Triton).
# If the final check fails, use scripts\setup_windows.ps1 (WSL2) instead.
# Usage, from the repository folder:  powershell -ExecutionPolicy Bypass -File scripts\setup_windows_native.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$NedoCommit = "d8584335350e9171096d852378e55f47f60b82b8"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Host "Install Git for Windows first"; exit 1 }
New-Item -ItemType Directory -Force -Path .envs | Out-Null

Write-Host "==> Official NeDO at $NedoCommit"
if (-not (Test-Path .envs\nedo\.git)) { git clone --quiet https://github.com/zhojyu/nedo .envs\nedo }
git -C .envs\nedo fetch --quiet origin
git -C .envs\nedo checkout --quiet $NedoCommit

Write-Host "==> Python environment (torch CUDA, triton-windows, Warp, Newton)"
if (-not (Test-Path .envs\windows\Scripts\python.exe)) { uv venv --quiet --python 3.12 .envs\windows }
$Py = Join-Path $Root ".envs\windows\Scripts\python.exe"
uv pip install --quiet --python $Py --index-url https://download.pytorch.org/whl/cu126 torch
# PyPI's Warp 1.18 for Windows is built with CUDA 13 and needs a CUDA 13 driver; the cu12 build runs on drivers from 525.
$Warp = "warp-lang @ https://github.com/NVIDIA/warp/releases/download/v1.18.0/warp_lang-1.18.0%2Bcu12-py3-none-win_amd64.whl"
uv pip install --quiet --python $Py triton-windows numpy scipy PyYAML trimesh "newton==1.8.0" $Warp

Write-Host "==> Checking (compiles Triton and Warp kernels the first time)"
& $Py scripts\check_cuda_env.py (Join-Path $Root ".envs\nedo")
if ($LASTEXITCODE -ne 0) { Write-Host "The native check failed. Use scripts\setup_windows.ps1 (WSL2) instead."; exit 1 }

Write-Host "==> Blender add-on (native mode: Run workers in WSL off)"
& (Join-Path $PSScriptRoot "install_addon.ps1") -Workers native
Write-Host "Done. In Blender: sidebar (N) > Newton. Solver 'NeDO', Device 'CUDA'."
