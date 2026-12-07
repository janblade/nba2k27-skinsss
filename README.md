# SkinSSS: skin shading mod for NBA 2K27 (OptiScaler plugin)

An [OptiScaler](https://github.com/janblade/OptiScaler-F5-DLSSNR-Multipass) ASI plugin and toolchain that replaces NBA 2K27's player
skin shading with our own: subsurface scattering, a dual-lobe skin highlight, skin ambient, and wet skin with
procedurally generated sweat. Shaders are swapped at pipeline creation (D3D12), so the game's files are not modified.

**Subsurface scattering**

![Scattering off and on](docs/scattering_off_on.jpg)

*Offline render, not a game screenshot. Dry skin under one hard side light; only the scattering changes. The right side
runs the mod's own blur formula over the rendered light, with more samples than the game and a skin-like 4 mm radius.
The game camera normally leaves this pass off; the mod turns it on automatically. Made with `tools/sweat/scatter_on_off.py`.*

**Sweat and highlights**

![Shoulder, before and after](docs/before_after_shoulder.jpg)
![Forehead, before and after](docs/before_after_forehead.jpg)

*Offline Blender renders that approximate the game's shading, not game screenshots. Both sides use the same body, lights,
camera and in-game sweat level (0.26, a few minutes into a match). Before: the game's own sweat maps and blend, without
scattering, as in the game camera. After: this mod's sweat maps, highlights and scattering. Made with
`tools/sweat/before_after.py`.*

**Offline only.** Use it in offline modes. Never use it online or alongside anti-cheat-protected modes.

## What it does

| Feature | Technique |
|---|---|
| Subsurface scattering | Burley normalized diffusion profile in the game's screen-space blur passes (3 compute shaders) |
| Skin lighting | Two-lobe GGX skin specular (after Jimenez et al. / d'Eon & Luebke) in the deferred skin-tile lighting compute shaders |
| Skin ambient | Separate ambient term so shadowed skin keeps its warmth |
| Replay quality | The game-camera head and arms shaders are swapped for the replay-quality variants |
| Wet skin | A damp film (gloss only, the skin keeps its pores) and raised water (relief + gloss), both continuous, so nothing pops or blinks as the camera moves. The game's sweat level is remapped: dry at tip-off, streaks after a few minutes of play |
| Sweat maps | Generated, not painted: a soft sheen where players sweat, thin rivulets that follow gravity over the body mesh, meander, taper and keep clear of each other, and beads on the forehead and upper lip. Plus a tiled micro-bead map |

All shader changes are our own designs from published techniques. No shader code from other games is used.

## Install

1. Install **[OptiScaler-F5](https://github.com/janblade/OptiScaler-F5-DLSSNR-Multipass/releases/latest)** in the game folder. It's the
   OptiScaler build this mod is made and tested with.
2. In `OptiScaler.ini`, under `[Plugins]`, set `LoadAsiPlugins=true`. It is off by default, and the mod doesn't load
   without it.
3. Close the game. If you already have `mods\char\fpglobal.iff` from another mod, back it up: the zip contains our own,
   which is [optional](#fpglobaliff-is-optional).
4. Download the latest `SkinSSS-<version>.zip` from
   [Releases](https://github.com/janblade/nba2k27-skinsss/releases) and extract it into the game folder (the one with
   `NBA2K27.exe`).

Check [Game versions](#game-versions) for the NBA 2K27 builds each release supports. To update the mod, extract the new zip
over the old one; keep a copy of `SkinSSS.ini` first if you changed settings.

To uninstall, delete `OptiScaler\plugins\SkinSSS.asi`, `SkinSSS.ini` and the `SkinSSS` folder next to them, and
`mods\char\fpglobal.iff`.

### fpglobal.iff is optional

`mods\char\fpglobal.iff` is a copy of the game's file in which we changed only the sweat maps. Scattering, skin highlights
and skin ambient work the same without it, or with another mod's version. To skip it, leave it out when you extract the zip.

Our head and arms shaders are made for our maps, so with other maps the sweat will look different, probably heavier and
shinier. To use the game's sweat shading instead, also delete the four files in `OptiScaler\plugins\SkinSSS` that start
with `1dfb2a7c`, `ba7a56a5`, `d2a73c1c` and `ff395d87`. The game camera then also goes back to its own head and arms shaders
instead of the replay-quality ones.

## Game versions

To see your build ID in Steam: right-click NBA 2K27 > Properties > Updates.

| SkinSSS | 26799507 (Dec 5, 2026) | 27078097 (Dec 8, 2026) | Newer builds |
|---|---|---|---|
| v1.1.0 | Yes | Yes | Scattering finds its settings by itself |
| v1.0.0 | Yes | No scattering; shaders and sweat work | No scattering |

Each release also supports the builds that older releases supported. On a newer build, parts that 2K changed fall back to
the game's own: a recompiled skin shader is simply not replaced, and scattering stays off if its settings can't be found
with certainty. The exception is `mods\char\fpglobal.iff`, a full copy of a game file: if players' eyes or sweat look wrong
after an update, remove it until there is a new release.

## Building from source

The repo contains no game files. The build reads the shaders, meshes and textures it needs from **your own** NBA 2K27
install and writes the result to `out\`, which is derived from the game and stays out of git.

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

The plugin usually copes by itself (see [Game versions](#game-versions)). Shaders that 2K recompiles get new digests:
`build_shaders.py` then stops with "no known shader set", and the new digests need adding to `tools\build\targets.py` and
to the name table in `SkinSSS.cpp`. Keep the old entries, so one release works on old and new builds. To check the
variable search on a new executable without starting the game, build and run `tools\skinsss\locate_test.cpp`. The patch
generators find their anchors by data flow, so they usually work on the recompiled shaders unchanged.

## Settings

Everything is on by default; there is nothing to press. To adjust the look, open the OptiScaler menu in the game (Insert by
default), go to **Plugins** and open the **Skin SSS** card:

![The Skin SSS card on the Plugins page of the OptiScaler menu](docs/settings_card.png)

| Setting | What it does | Release value |
|---|---|---|
| Screen-space skin scattering | Scattering on or off | On |
| Scatter distance | How far light spreads under the skin. Higher = softer | 1.63 |
| Strength | How much of the scattered light is used | 1.00 |
| Green / Blue spread | Colour of the shadow edges. Lower green = redder | 0.40 / 0.20 |
| Pre/post albedo mix | 1 keeps pores, freckles and stubble sharp | 1.00 |
| Eye caustics | Light focused through the eye | 2.00 |
| Samples | Higher = smoother, costs GPU time | 24 |
| Skin shader | **Ours** or the **Game shader**, to compare live | Ours |

Changes show right away. Press **Save** to keep them for the next launch; they go in `SkinSSS.ini` next to the plugin.
**Game look** sets distance, strength and colour to the game's values. **Plugin defaults** is a much stronger look
(distance 5.7, strength 1.89), not the release values above.

F6 is an optional shortcut that switches the scattering off and back on, for comparing (`ToggleKey = 0` in the ini
disables it).

## Repository layout

- `build.ps1`, `install.ps1`: build everything and install it. `release.ps1` packs the release zip.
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

MIT, see [LICENSE](LICENSE). It covers the code in this repository only, not anything from the game. The release's
`.mod.dxbc` shaders and `fpglobal.iff` are modified game files; their original content belongs to its owners.

Third party:
- `tools/skinsss/sdk/`: OptiScaler plugin SDK header, MIT (see its LICENSE).
- Microsoft Detours (MIT) and DirectX Shader Compiler (University of Illinois/NCSA): fetched at build time.
  Detours is linked into the released plugin.

References: Burley, "Extending the Disney BRDF to a BSDF with Integrated Subsurface Scattering" (2015); Jimenez et al.,
"Separable Subsurface Scattering" (2015); d'Eon & Luebke, "Advanced Techniques for Realistic Real-Time Skin
Rendering" (GPU Gems 3); Lagarde, "Water drop" series (2013).

NBA 2K27 is a trademark of its owners. This is an unofficial fan mod, not affiliated with or endorsed by them.
