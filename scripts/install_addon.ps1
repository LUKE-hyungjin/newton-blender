# Install the add-on into every Blender 4.2+ on this PC. Called by setup_windows.ps1 (-Workers wsl) and
# setup_windows_native.ps1 (-Workers native). Set $env:BLENDER to a blender.exe to use only that one.
param([Parameter(Mandatory = $true)][ValidateSet("wsl", "native")][string]$Workers, [string]$Distro = "")
# Blender writes warnings to stderr; with "Stop" Windows PowerShell 5.1 would turn them into terminating errors.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$Addon = Join-Path $Root "addon\newton_blender"
$Script = Join-Path $Root "scripts\install_addon.py"

if ($env:BLENDER) {
    $Blenders = @($env:BLENDER)
} else {
    $Blenders = @(
        Get-ChildItem "$env:ProgramFiles\Blender Foundation\*\blender.exe" -ErrorAction SilentlyContinue
        Get-ChildItem "${env:ProgramFiles(x86)}\Steam\steamapps\common\Blender\blender.exe" -ErrorAction SilentlyContinue
    ) | ForEach-Object { $_.FullName }
}
if (-not $Blenders) {
    Write-Host "  No Blender found. Install Blender 4.2 or later and run this again, or set `$env:BLENDER to blender.exe."
    exit 1
}
foreach ($Blender in $Blenders) {
    # Two processes: Blender only finds a newly linked extension when it starts.
    $Out = & $Blender -b --python-exit-code 1 --python $Script -- link $Addon 2>&1
    if ($LASTEXITCODE -eq 0) { $Out += & $Blender -b --python-exit-code 1 --python $Script -- enable $Workers $Distro 2>&1 }
    if ($LASTEXITCODE -eq 0) {
        $Out | Where-Object { "$_" -like "newton-blender:*" } | ForEach-Object { Write-Host ("  " + "$_".Substring(15).Trim()) }
    } else {
        Write-Host "  could not install into ${Blender}:"
        $Out | Select-Object -Last 5 | ForEach-Object { Write-Host "    $_" }
    }
}
