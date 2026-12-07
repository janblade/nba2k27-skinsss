# Builds dxa.exe (DXIL assembler: LLVM IR text -> DXIL container) from DirectXShaderCompiler v1.9.2602 (MIT).
# Source: J:\DEV\GTAVI\_skin-sss\_deps\dxc   Build: J:\DEV\GTAVI\_skin-sss\_deps\dxc-build   Needs VS2022 at D:\DEV\VS2022.
$ErrorActionPreference = 'Stop'
$src = 'J:\DEV\GTAVI\_skin-sss\_deps\dxc'
$bld = 'J:\DEV\GTAVI\_skin-sss\_deps\dxc-build'
$cmake = 'D:\DEV\VS2022\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
$ninjaDir = 'D:\DEV\VS2022\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja'
$vcvars = 'D:\DEV\VS2022\VC\Auxiliary\Build\vcvars64.bat'
$installer = 'C:\Program Files (x86)\Microsoft Visual Studio\Installer'
New-Item -ItemType Directory -Force $bld | Out-Null
$bat = Join-Path $bld '_build.bat'
@"
@echo off
set "PATH=$installer;$ninjaDir;%PATH%"
call "$vcvars" >nul
cd /d "$bld"
"$cmake" -G Ninja -C "$src\cmake\caches\PredefinedParams.cmake" -DCMAKE_BUILD_TYPE=Release ^
  -DHLSL_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_TESTS=OFF -DCLANG_INCLUDE_TESTS=OFF -DSPIRV_BUILD_TESTS=OFF ^
  -DENABLE_SPIRV_CODEGEN=OFF -DHLSL_BUILD_DXILCONV=OFF -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_DOCS=OFF "$src" || exit /b 1
"$cmake" --build . --target dxa dxcompiler || exit /b 1
"@ | Set-Content $bat -Encoding ascii
cmd /c ""$bat" > "$bld\build.log" 2>&1"
if ($LASTEXITCODE -ne 0) { throw "dxa build failed ($LASTEXITCODE)" }
Get-ChildItem $bld\bin -Filter dx*.* | Select-Object Name, Length
