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
$Addon = Join-Path $Root "addon\newton_blender"
Get-ChildItem -Directory (Join-Path $env:APPDATA "Blender Foundation\Blender") -ErrorAction SilentlyContinue |
    Where-Object { [version]$_.Name -ge [version]"4.2" } | ForEach-Object {
        $Ext = Join-Path $_.FullName "extensions\user_default"
        New-Item -ItemType Directory -Force -Path $Ext | Out-Null
        $Link = Join-Path $Ext "newton_blender"
        if (Test-Path $Link) { (Get-Item $Link).Delete() }
        New-Item -ItemType Junction -Path $Link -Target $Addon | Out-Null
        Write-Host "  linked into Blender $($_.Name)"
    }
$Enable = "import addon_utils, bpy; addon_utils.disable('newton_blender', default_set=True); addon_utils.enable('bl_ext.user_default.newton_blender', default_set=True, persistent=True); bpy.context.preferences.addons['bl_ext.user_default.newton_blender'].preferences.use_wsl = False; bpy.ops.wm.save_userpref()"
Get-ChildItem "$env:ProgramFiles\Blender Foundation\*\blender.exe" -ErrorAction SilentlyContinue | ForEach-Object {
    & $_.FullName -b --python-expr $Enable *> $null
    Write-Host "  enabled in $($_.FullName)"
}
Write-Host "Done. In Blender: sidebar (N) > Newton. Solver 'NeDO (NVIDIA GPU)', Device 'CUDA'."
