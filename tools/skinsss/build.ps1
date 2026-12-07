# Builds SkinSSS.asi (OptiScaler ASI plugin). Needs Visual Studio 2022 at D:\DEV\VS2022 and the Detours copy in
# D:\DEV\OptiScaler-NR\OptiScaler-NR\OptiScaler (the one OptiScaler builds against).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$vcvars = 'D:\DEV\VS2022\VC\Auxiliary\Build\vcvars64.bat'
$installer = 'C:\Program Files (x86)\Microsoft Visual Studio\Installer'
$detours = 'D:\DEV\OptiScaler-NR\OptiScaler-NR\OptiScaler'
Remove-Item "$here\SkinSSS.dll","$here\SkinSSS.asi" -ErrorAction SilentlyContinue
$bat = Join-Path $here '_build.bat'
@"
@echo off
set "PATH=$installer;%PATH%"
call "$vcvars" >nul
cd /d "$here"
cl /nologo /std:c++20 /EHsc /W4 /O2 /MT /DNDEBUG /D_CRT_SECURE_NO_WARNINGS /I"$detours\include\detours" /LD SkinSSS.cpp user32.lib d3d12.lib dxgi.lib /link /OUT:SkinSSS.dll /DLL "$detours\library\detours\detours.lib" || exit /b 1
"@ | Set-Content $bat -Encoding ascii
cmd /c ""$bat" > "$here\build.log" 2>&1"
$rc = $LASTEXITCODE
Get-Content "$here\build.log"
Remove-Item $bat,"$here\*.obj","$here\SkinSSS.exp","$here\SkinSSS.lib" -ErrorAction SilentlyContinue
if ($rc -ne 0 -or -not (Test-Path "$here\SkinSSS.dll")) { throw 'build failed' }
Copy-Item "$here\SkinSSS.dll" "$here\SkinSSS.asi" -Force
Write-Host "built SkinSSS.asi ($((Get-Item "$here\SkinSSS.asi").Length) bytes)"
