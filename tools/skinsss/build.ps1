# Builds SkinSSS.asi (OptiScaler ASI plugin). Needs Visual Studio 2022 (C++ tools) and git.
# Detours: -Detours <dir> or $env:DETOURS_DIR, either OptiScaler's copy (include\detours + library\detours\detours.lib)
# or a Microsoft Detours build (include\ + lib.X64\). Default: clones github.com/microsoft/Detours into _deps\Detours
# and builds it.
param([string]$Detours = $env:DETOURS_DIR)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent (Split-Path -Parent $here)
. "$root\tools\common\vsenv.ps1"

function Invoke-Bat([string]$path, [string]$body, [string]$log) {
    "@echo off`r`nset `"PATH=$vsinst;%PATH%`"`r`ncall `"$vcvars`" >nul 2>&1`r`n$body`r`n" | Set-Content $path -Encoding ascii
    cmd /c "`"$path`" > `"$log`" 2>&1"
    $rc = $LASTEXITCODE
    Remove-Item $path -ErrorAction SilentlyContinue
    return $rc
}

if (-not $Detours) {
    $Detours = "$root\_deps\Detours"
    if (-not (Test-Path "$Detours\lib.X64\detours.lib")) {
        if (-not (Test-Path $Detours)) {
            cmd /c "git clone --depth 1 https://github.com/microsoft/Detours `"$Detours`" 2>&1" | Out-Host
            if ($LASTEXITCODE) { throw 'git clone Detours failed' }
        }
        $null = Invoke-Bat "$Detours\_build.bat" "cd /d `"$Detours\src`"`r`nnmake" "$Detours\build.log"
        if (-not (Test-Path "$Detours\lib.X64\detours.lib")) { throw "Detours build failed, see $Detours\build.log" }
    }
}
if (Test-Path "$Detours\library\detours\detours.lib") { $inc = "$Detours\include\detours"; $lib = "$Detours\library\detours\detours.lib" }
else { $inc = "$Detours\include"; $lib = "$Detours\lib.X64\detours.lib" }

Remove-Item "$here\SkinSSS.dll", "$here\SkinSSS.asi" -ErrorAction SilentlyContinue
$cl = "cd /d `"$here`"`r`ncl /nologo /std:c++20 /EHsc /W4 /O2 /MT /DNDEBUG /D_CRT_SECURE_NO_WARNINGS /I`"$inc`" /LD SkinSSS.cpp user32.lib d3d12.lib dxgi.lib /link /OUT:SkinSSS.dll /DLL `"$lib`""
$rc = Invoke-Bat "$here\_build.bat" $cl "$here\build.log"
Get-Content "$here\build.log"
Remove-Item "$here\*.obj", "$here\SkinSSS.exp", "$here\SkinSSS.lib" -ErrorAction SilentlyContinue
if ($rc -ne 0 -or -not (Test-Path "$here\SkinSSS.dll")) { throw 'build failed' }
Copy-Item "$here\SkinSSS.dll" "$here\SkinSSS.asi" -Force
Write-Host "built SkinSSS.asi ($((Get-Item "$here\SkinSSS.asi").Length) bytes)"
