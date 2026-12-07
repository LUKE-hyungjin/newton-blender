# Set up newton-blender on a Windows PC with an NVIDIA GPU.
# Blender runs on Windows; the solvers run inside WSL2, where the official NeDO code and CUDA work.
# Usage, from the repository folder in PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "==> WSL2"
wsl.exe --status *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "WSL is not installed. In PowerShell as administrator run:  wsl --install -d Ubuntu-24.04"
    Write-Host "Reboot, open Ubuntu once to create a user, then run this script again."
    exit 1
}

Write-Host "==> Solver environment inside WSL (several GB the first time)"
$Drive = $Root.Substring(0, 1).ToLower()
$WslRoot = "/mnt/$Drive" + $Root.Substring(2).Replace("\", "/")
wsl.exe -e bash -lc "bash '$WslRoot/scripts/setup_wsl.sh'"
if ($LASTEXITCODE -ne 0) { Write-Host "setup_wsl.sh failed; see the output above"; exit 1 }

Write-Host "==> Blender add-on"
& (Join-Path $PSScriptRoot "install_addon.ps1") -Workers wsl
Write-Host "Done. In Blender: sidebar (N) > Newton. Solver 'NeDO', Device 'CUDA'."
