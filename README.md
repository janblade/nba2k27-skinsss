# SkinSSS: skin shading mod for NBA 2K27 (OptiScaler plugin)

An [OptiScaler](https://github.com/optiscaler/OptiScaler) ASI plugin and toolchain that replaces NBA 2K27's player
skin shading with our own: subsurface scattering, a dual-lobe skin highlight, skin ambient, and wet skin with
procedurally generated sweat. Shaders are swapped at pipeline creation (D3D12), so the game's files are not modified.

**Offline only.** Use it in offline modes. Never use it online or alongside anti-cheat-protected modes.

## What it does

| Feature | Technique |
|---|---|
| Subsurface scattering | Burley normalized diffusion profile in the game's screen-space blur passes (3 compute shaders) |
| Skin lighting | Two-lobe GGX skin specular (after Jimenez et al. / d'Eon & Luebke) in the deferred skin-tile lighting compute shaders |
| Skin ambient | Separate ambient term so shadowed skin keeps its warmth |
| Replay quality | The game-camera head and arms shaders are swapped for the replay-quality variants |
| Wet skin | Damp film (gloss only) vs. beads and rivulets (relief + gloss), slight darkening under water and at the contact line, per-player variation from a hash of the character instance, and a remap of the game's sweat level so players start dry and sweat up during play |
| Sweat maps | Generated, not painted: gravity flow over the mesh UVs; beads nucleate, pin, run, meander, sweep up other beads, leave residue and pool at the end of the trail. Plus a tiled micro-bead map |

All shader changes are our own designs from published techniques. No shader code from other games is used.

## Building

The repo contains no game files. The build reads the shaders, meshes and textures it needs from **your own** NBA 2K27
install and writes the result to `out\`. Don't share `out\`: it is derived from the game.

### Requirements

- Windows, NBA 2K27 (Steam, December 2026 update) and OptiScaler in the game folder
- Visual Studio 2022 with the C++ desktop workload (includes CMake), and git
- Python 3.10+ with `pip install -r requirements.txt` (numpy, Pillow)
- DirectX Shader Compiler on PATH (`dxc`, `dxv`): `winget install Microsoft.DirectX.ShaderCompiler`

### Steps (PowerShell, from the repo folder)

```powershell
.\tools\dxa\build_dxa.ps1                     # once: clones DXC v1.9.2602, builds the dxa assembler (takes a while)
.\build.ps1 -Game 'D:\Steam\steamapps\common\NBA 2K27'
.\install.ps1 -Game 'D:\Steam\steamapps\common\NBA 2K27'    # game closed; backs up what it replaces
```

`-Game` defaults to `$env:NBA2K27_DIR`, then to the default Steam folder. `install.ps1 -Uninstall` removes the mod
again; your `SkinSSS.ini` is kept.

`build.ps1` runs three parts. You can skip any of them with `-SkipPlugin`, `-SkipShaders` or `-SkipSweat`:

1. **Plugin:** `tools\skinsss\build.ps1` builds `SkinSSS.asi`. It fetches and builds Microsoft Detours into `_deps\`
   unless `-Detours` / `$env:DETOURS_DIR` points at a copy, for example the one OptiScaler builds against.
2. **Shaders:** `tools\build\build_shaders.py` finds each target shader in `localbuildglobal.iff` by its DXBC digest
   (`tools\build\targets.py`), disassembles it, patches it with our generators, then reassembles, validates and signs
   it. The output is `out\SkinSSS\<digest>.mod.dxbc`.
3. **Sweat:** `tools\build\build_sweat.py` exports one player's body mesh and computes the sweat flow in UV space. It
   generates our sweat maps and packs them into `out\mods\char\fpglobal.iff`.

### After a game update

The plugin checks the game executable and stays off on an unknown build; its log says so. Shaders that 2K recompiles
get new digests. `build_shaders.py` then stops with "no known shader set", and the new digests need adding to
`tools\build\targets.py` and to the name table in `SkinSSS.cpp`. A new executable also needs an
entry in the plugin's build table (`kBuilds` in `SkinSSS.cpp`). The patch generators find their anchors by data flow,
so they usually work on the recompiled shaders unchanged.

## Settings

Settings are in the **Skin SSS** card in the OptiScaler menu (Plugins) and in `SkinSSS.ini` next to the plugin. F6
toggles the scattering. The card switches between our shaders and the game's for A/B comparison.

## Repository layout

- `build.ps1`, `install.ps1`: build everything and install it.
- `tools/skinsss/`: the plugin (`SkinSSS.cpp`), its settings and its build script.
- `tools/build/`: the shader and sweat build drivers and the per-build shader targets.
- `tools/dxa/`: DXIL IR patching (`patch_ir.py`) and the patch generators (`patches/`). `build_dxa.ps1` builds the
  DXIL assembler.
- `tools/lbg_patch/`: shader container rebuild, validation and signing (`patch_shader`). It also has an older route
  that patched `localbuildglobal.iff` directly.
- `tools/sweat/`: sweat flow, map generation, Blender look-dev and packing.
- `tools/common/`: read-only access to the game's archives (it uses the game's own Oodle DLL), a BC7 encoder, and
  Visual Studio discovery.
- `tools/skincap/`, `tools/lut/`: research tools (offline frame capture, scattering lookup tables).

## License

MIT, see [LICENSE](LICENSE). It covers the code in this repository only, not anything from the game.

Third party:
- `tools/skinsss/sdk/`: OptiScaler plugin SDK header, MIT (see its LICENSE).
- Fetched at build time and not included: Microsoft Detours (MIT), DirectX Shader Compiler (University of
  Illinois/NCSA).

References: Burley, "Extending the Disney BRDF to a BSDF with Integrated Subsurface Scattering" (2015); Jimenez et al.,
"Separable Subsurface Scattering" (2015); d'Eon & Luebke, "Advanced Techniques for Realistic Real-Time Skin
Rendering" (GPU Gems 3); Lagarde, "Water drop" series (2013).

NBA 2K27 is a trademark of its owners. This is an unofficial fan mod, not affiliated with or endorsed by them.
