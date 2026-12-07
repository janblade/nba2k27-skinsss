# release.ps1 -Version v1.0.0 [-Out <build output>] - packs dist\SkinSSS-<version>.zip from a finished build (build.ps1).
# The zip mirrors the game folder: extract it there. Its shaders and fpglobal.iff are modified game files, so they go in
# the release download only, never in the git repo.
param([Parameter(Mandatory)][string]$Version, [string]$Out = "$PSScriptRoot\out")
$ErrorActionPreference = 'Stop'
$dist = "$PSScriptRoot\dist"
$s = "$dist\stage"
Remove-Item $dist -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory "$s\OptiScaler\plugins\SkinSSS", "$s\mods\char", "$s\SkinSSS-docs" | Out-Null
Copy-Item "$Out\SkinSSS.asi", "$Out\SkinSSS.ini" "$s\OptiScaler\plugins"
Copy-Item "$Out\SkinSSS\*.mod.dxbc" "$s\OptiScaler\plugins\SkinSSS"
Copy-Item "$Out\mods\char\fpglobal.iff" "$s\mods\char"
Copy-Item "$PSScriptRoot\README.md" "$s\SkinSSS-docs"
Copy-Item "$PSScriptRoot\LICENSE" "$s\SkinSSS-docs\LICENSE.txt"
Copy-Item "$PSScriptRoot\tools\skinsss\sdk\LICENSE" "$s\SkinSSS-docs\OptiScaler-SDK-LICENSE.txt"
Copy-Item "$PSScriptRoot\_deps\Detours\LICENSE" "$s\SkinSSS-docs\Detours-LICENSE.txt"
Compress-Archive "$s\*" "$dist\SkinSSS-$Version.zip"
Remove-Item $s -Recurse
Get-Item "$dist\SkinSSS-$Version.zip" | Select-Object FullName, Length
