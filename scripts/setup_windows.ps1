# Set up newton-blender on a Windows PC with an NVIDIA GPU.
# Blender runs on Windows; the solvers run inside WSL2, where the official NeDO code and CUDA work.
# Usage, from the repository folder in PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
# -Distro picks the WSL distribution; by default it is the first one that has bash (Docker Desktop's has none).
param([string]$Distro = "")
# wsl.exe writes warnings to stderr; with "Stop" Windows PowerShell 5.1 would turn them into terminating errors.
# Every step checks $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "==> WSL2"
wsl.exe --status *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "WSL is not installed. In PowerShell as administrator run:  wsl --install -d Ubuntu-24.04"
    Write-Host "Reboot, open Ubuntu once to create a user, then run this script again."
    exit 1
}
if (-not $Distro) {
    # wsl.exe prints this list in UTF-16, which arrives here with a NUL between characters.
    $Names = (wsl.exe -l -q) -replace "`0", "" | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }
    foreach ($Name in $Names) {
        wsl.exe -d $Name -e bash -c true *> $null
        if ($LASTEXITCODE -eq 0) { $Distro = $Name; break }
    }
    if (-not $Distro) {
        Write-Host "No WSL distribution with bash. In PowerShell as administrator run:  wsl --install -d Ubuntu-24.04"
        exit 1
    }
}
Write-Host "  using $Distro"

Write-Host "==> System packages inside WSL (git; gcc and Python headers for Triton's kernels)"
# As root through wsl.exe, so it needs no sudo password.
wsl.exe -d $Distro -u root -e bash -c "command -v git >/dev/null && command -v gcc >/dev/null && ls /usr/include/python3*/Python.h >/dev/null 2>&1 || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git gcc python3-dev; }"
if ($LASTEXITCODE -ne 0) { Write-Host "Could not install git, gcc and python3-dev in $Distro; see the output above"; exit 1 }

Write-Host "==> Solver environment inside WSL (several GB the first time)"
$Drive = $Root.Substring(0, 1).ToLower()
$WslRoot = "/mnt/$Drive" + $Root.Substring(2).Replace("\", "/")
wsl.exe -d $Distro -e bash -lc "bash '$WslRoot/scripts/setup_wsl.sh'"
if ($LASTEXITCODE -ne 0) { Write-Host "setup_wsl.sh failed; see the output above"; exit 1 }

Write-Host "==> Blender add-on"
& (Join-Path $PSScriptRoot "install_addon.ps1") -Workers wsl -Distro $Distro
Write-Host "Done. In Blender: sidebar (N) > Newton. Solver 'NeDO', Device 'CUDA'."
