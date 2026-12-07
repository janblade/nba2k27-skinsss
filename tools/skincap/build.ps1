# Builds SkinCap.asi (OptiScaler ASI plugin) and skincap_selftest.exe. Needs Visual Studio 2022 at D:\DEV\VS2022
# and the Detours copy in D:\DEV\OptiScaler-NR\OptiScaler (the one OptiScaler builds against).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$vcvars = 'D:\DEV\VS2022\VC\Auxiliary\Build\vcvars64.bat'
if (-not (Test-Path $vcvars)) { throw "vcvars64.bat not found at $vcvars" }
$detours = 'D:\DEV\OptiScaler-NR\OptiScaler-NR\OptiScaler'
Remove-Item 'SkinCap.dll','SkinCap.asi','skincap_selftest.exe' -ErrorAction SilentlyContinue
$installer = 'C:\Program Files (x86)\Microsoft Visual Studio\Installer'
$cmd = @"
@echo off
set "PATH=$installer;%PATH%"
call "$vcvars" >nul
cl /nologo /std:c++20 /EHsc /W4 /O2 /MT /DNDEBUG /I"$detours\include\detours" /LD SkinCap.cpp /link /OUT:SkinCap.dll /DLL "$detours\library\detours\detours.lib" || exit /b 1
cl /nologo /std:c++20 /EHsc /W4 /O2 /MT skincap_selftest.cpp /link /OUT:skincap_selftest.exe || exit /b 1
"@
$bat = Join-Path $here '_build.bat'
Set-Content -Path $bat -Value $cmd -Encoding ascii
cmd /c "cd /d $here && $bat"
$rc = $LASTEXITCODE
Remove-Item $bat,'*.obj','SkinCap.exp','SkinCap.lib' -ErrorAction SilentlyContinue
if ($rc -ne 0 -or -not (Test-Path 'SkinCap.dll')) { throw 'build failed' }
Copy-Item 'SkinCap.dll' 'SkinCap.asi' -Force
Write-Host "built SkinCap.asi ($((Get-Item 'SkinCap.asi').Length) bytes)"
