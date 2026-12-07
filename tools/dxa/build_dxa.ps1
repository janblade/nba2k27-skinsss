# Builds dxa.exe (DXIL assembler: LLVM IR text -> DXIL container) from DirectXShaderCompiler v1.9.2602 (MIT) into
# _deps\dxc-build\bin. Clones the source into _deps\dxc if it isn't there. Needs Visual Studio 2022 (C++ tools with the
# CMake component), git and Python. Takes a while: it builds LLVM.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path))
. "$root\tools\common\vsenv.ps1"
$src = "$root\_deps\dxc"
$bld = "$root\_deps\dxc-build"
$cmakeDir = "$vsroot\Common7\IDE\CommonExtensions\Microsoft\CMake"
if (-not (Test-Path "$src\CMakeLists.txt")) {
    cmd /c "git clone --depth 1 --branch v1.9.2602 --recurse-submodules --shallow-submodules https://github.com/microsoft/DirectXShaderCompiler `"$src`" 2>&1" | Out-Host
    if ($LASTEXITCODE) { throw 'git clone DirectXShaderCompiler failed' }
}
New-Item -ItemType Directory -Force $bld | Out-Null
$bat = Join-Path $bld '_build.bat'
@"
@echo off
set "PATH=$vsinst;$cmakeDir\CMake\bin;$cmakeDir\Ninja;%PATH%"
call "$vcvars" >nul 2>&1
cd /d "$bld"
cmake -G Ninja -C "$src\cmake\caches\PredefinedParams.cmake" -DCMAKE_BUILD_TYPE=Release ^
  -DHLSL_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_TESTS=OFF -DCLANG_INCLUDE_TESTS=OFF -DSPIRV_BUILD_TESTS=OFF ^
  -DENABLE_SPIRV_CODEGEN=OFF -DHLSL_BUILD_DXILCONV=OFF -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_DOCS=OFF "$src" || exit /b 1
cmake --build . --target dxa dxcompiler || exit /b 1
"@ | Set-Content $bat -Encoding ascii
cmd /c "`"$bat`" > `"$bld\build.log`" 2>&1"
if ($LASTEXITCODE -ne 0) { throw "dxa build failed ($LASTEXITCODE), see $bld\build.log" }
Get-ChildItem $bld\bin -Filter dx*.* | Select-Object Name, Length
