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
$Addon = Join-Path $Root "addon\newton_blender"
$Versions = Get-ChildItem -Directory (Join-Path $env:APPDATA "Blender Foundation\Blender") -ErrorAction SilentlyContinue |
    Where-Object { [version]$_.Name -ge [version]"4.2" }
foreach ($v in $Versions) {
    $Ext = Join-Path $v.FullName "extensions\user_default"
    New-Item -ItemType Directory -Force -Path $Ext | Out-Null
    $Link = Join-Path $Ext "newton_blender"
    if (Test-Path $Link) { (Get-Item $Link).Delete() }
    New-Item -ItemType Junction -Path $Link -Target $Addon | Out-Null
    Write-Host "  linked into Blender $($v.Name)"
}
$Enable = "import addon_utils, bpy; addon_utils.disable('newton_blender', default_set=True); addon_utils.enable('bl_ext.user_default.newton_blender', default_set=True, persistent=True); bpy.context.preferences.addons['bl_ext.user_default.newton_blender'].preferences.use_wsl = True; bpy.ops.wm.save_userpref()"
Get-ChildItem "$env:ProgramFiles\Blender Foundation\*\blender.exe" -ErrorAction SilentlyContinue | ForEach-Object {
    & $_.FullName -b --python-expr $Enable *> $null
    Write-Host "  enabled in $($_.FullName)"
}
Write-Host "Done. In Blender: sidebar (N) > Newton. Solver 'NeDO (NVIDIA GPU)', Device 'CUDA'."
