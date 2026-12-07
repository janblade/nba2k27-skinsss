# vsenv.ps1 - dot-source to get $vcvars and $vsinst (Visual Studio 2022 x64 C++ tools) via vswhere,
# or from $env:VS2022_DIR.
$VsPath = $env:VS2022_DIR
$vsinst = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer"
if (-not $VsPath) {
    $vswhere = "$vsinst\vswhere.exe"
    if (Test-Path $vswhere) {
        $VsPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    }
}
if (-not $VsPath -or -not (Test-Path "$VsPath\VC\Auxiliary\Build\vcvars64.bat")) {
    throw 'Visual Studio 2022 with C++ tools not found (set VS2022_DIR)'
}
$vsroot = $VsPath
$vcvars = "$VsPath\VC\Auxiliary\Build\vcvars64.bat"
