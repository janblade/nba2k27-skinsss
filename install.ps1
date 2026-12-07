# install.ps1 - copies the build output (.\out, see build.ps1) into the game. Refuses while the game runs, and backs up
# every file it would replace to out\_backup\<time> first. Needs OptiScaler installed in the game folder.
#   -Uninstall   removes the plugin, its shaders and the sweat override (your SkinSSS.ini is kept)
param(
    [string]$Game = $(if ($env:NBA2K27_DIR) { $env:NBA2K27_DIR } else { 'C:\Program Files (x86)\Steam\steamapps\common\NBA 2K27' }),
    [string]$Out = "$PSScriptRoot\out",
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
if (Get-Process NBA2K27 -ErrorAction SilentlyContinue) { throw 'NBA 2K27 is running: close it first' }
$plugins = Get-ChildItem $Game -Directory | Where-Object Name -eq 'OptiScaler' | Select-Object -First 1
if (-not $plugins) { throw "no OptiScaler folder in $Game (install OptiScaler first)" }
$plugins = Join-Path $plugins.FullName 'plugins'
$sweat = Join-Path $Game 'mods\char\fpglobal.iff'

$backup = Join-Path $Out ("_backup\" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Force $backup | Out-Null
foreach ($f in "$plugins\SkinSSS.asi", "$plugins\SkinSSS.ini", $sweat) { if (Test-Path $f) { Copy-Item $f $backup } }
if (Test-Path "$plugins\SkinSSS") { Copy-Item "$plugins\SkinSSS" $backup -Recurse }
Write-Host "backup: $backup"

if ($Uninstall) {
    Remove-Item "$plugins\SkinSSS.asi", $sweat -ErrorAction SilentlyContinue
    Remove-Item "$plugins\SkinSSS" -Recurse -ErrorAction SilentlyContinue
    Write-Host 'removed SkinSSS'
    return
}
foreach ($f in "$Out\SkinSSS.asi", "$Out\SkinSSS\", "$Out\mods\char\fpglobal.iff") { if (-not (Test-Path $f)) { throw "missing ${f}: run build.ps1 first" } }
New-Item -ItemType Directory -Force "$plugins\SkinSSS", (Split-Path $sweat) | Out-Null
Remove-Item "$plugins\SkinSSS\*.mod.dxbc" -ErrorAction SilentlyContinue
Copy-Item "$Out\SkinSSS\*.mod.dxbc" "$plugins\SkinSSS\"
Copy-Item "$Out\SkinSSS.asi" $plugins -Force
if (-not (Test-Path "$plugins\SkinSSS.ini")) { Copy-Item "$Out\SkinSSS.ini" $plugins }
Copy-Item "$Out\mods\char\fpglobal.iff" $sweat -Force
Write-Host "installed: $((Get-ChildItem "$plugins\SkinSSS").Count) shaders, plugin, sweat maps"
