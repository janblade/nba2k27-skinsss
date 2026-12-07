# build.ps1 - builds everything from your own NBA 2K27 install into .\out (or -Out):
#   out\SkinSSS.asi, out\SkinSSS.ini      the plugin
#   out\SkinSSS\*.mod.dxbc               our patched shaders (built from the game's own)
#   out\mods\char\fpglobal.iff           our sweat maps
# Then (game closed) .\install.ps1 copies them into the game.
# Needs: Visual Studio 2022 (C++), git, Python 3.10+ with numpy + Pillow (pip install -r requirements.txt),
# DirectX Shader Compiler (dxc + dxv on PATH: winget install Microsoft.DirectX.ShaderCompiler), and dxa
# (tools\dxa\build_dxa.ps1, run once). Everything in out\ is derived from the game: don't share it.
param(
    [string]$Game = $(if ($env:NBA2K27_DIR) { $env:NBA2K27_DIR } else { 'C:\Program Files (x86)\Steam\steamapps\common\NBA 2K27' }),
    [string]$Out = "$PSScriptRoot\out",
    [switch]$SkipPlugin, [switch]$SkipShaders, [switch]$SkipSweat
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path "$Game\NBA2K27.exe")) { throw "NBA 2K27 not found at $Game (use -Game)" }
$env:NBA2K27_DIR = $Game
New-Item -ItemType Directory -Force $Out | Out-Null
foreach ($t in 'dxc', 'dxv', 'python') { if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { throw "$t not on PATH" } }
if (-not $SkipShaders -and -not (Test-Path "$PSScriptRoot\_deps\dxc-build\bin\dxa.exe")) { throw 'dxa not built: run tools\dxa\build_dxa.ps1 once' }

if (-not $SkipPlugin) {
    & "$PSScriptRoot\tools\skinsss\build.ps1"
    Copy-Item "$PSScriptRoot\tools\skinsss\SkinSSS.asi", "$PSScriptRoot\tools\skinsss\SkinSSS.ini" $Out -Force
}
if (-not $SkipShaders) {
    python "$PSScriptRoot\tools\build\build_shaders.py" $Out
    if ($LASTEXITCODE) { throw 'shader build failed' }
}
if (-not $SkipSweat) {
    python "$PSScriptRoot\tools\build\build_sweat.py" $Out
    if ($LASTEXITCODE) { throw 'sweat build failed' }
}
Write-Host "done: $Out"
