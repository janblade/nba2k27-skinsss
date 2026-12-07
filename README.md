# SkinSSS: skin shading mod for NBA 2K27 (OptiScaler plugin)

An [OptiScaler](https://github.com/optiscaler/OptiScaler) ASI plugin and toolchain that replaces NBA 2K27's player
skin shading with our own: subsurface scattering, a dual-lobe skin highlight, skin ambient, and wet skin with
procedurally generated sweat. It works by swapping shaders at pipeline creation (D3D12), so the game's files are
not modified.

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

## Repository layout

- `tools/skinsss/`: the plugin (`SkinSSS.cpp`), its settings (`SkinSSS.ini`), and the build script. The plugin checks the
  game executable against known builds (Aug 2026 and the Dec 2026 update) and stays off for unknown builds.
- `tools/dxa/`: DXIL IR patching (`patch_ir.py`). `patches/gen_*.py` generate patch specs by data flow from the
  game's disassembled shaders. `build_dxa.ps1` builds the DXIL assembler from DXC.
- `tools/sweat/`: sweat map generation (`flowfield.py`, `sweatgen.py`, `beadtile.py`), Blender look-dev
  (`blender_lookdev.py`), and packing into a `mods\char\fpglobal.iff` override (`sweatpack.py`).
- `tools/lbg_patch/`: an earlier route that patched `localbuildglobal.iff` directly.
- `tools/skincap/`: an offline capture plugin used to find the skin passes.
- `tools/lut/`: tools for the scattering lookup tables.

## What is not in this repo

No game files or anything derived from them: no shaders (`*.mod.dxbc`), no sweat pack (`fpglobal.iff`), no
disassembly. These are built locally from your own copy of the game. Some build steps (archive extraction, the
per-update shader matching) still use local scripts that aren't published yet, so the pipeline isn't
reproducible from this repo alone.

## Building the plugin

Run `tools/skinsss/build.ps1`. It needs Visual Studio 2022 and Detours (the copy OptiScaler builds against); edit
the paths at the top of the script. Put `SkinSSS.asi`, `SkinSSS.ini` and the `SkinSSS\` shader folder in
`<game>\OptiScaler\plugins\`. Settings are in the "Skin SSS" card in the OptiScaler menu (Plugins).

## Credits

- `tools/skinsss/sdk/`: OptiScaler plugin SDK header, MIT (see its LICENSE).
- References: Burley, "Extending the Disney BRDF to a BSDF with Integrated Subsurface Scattering" (2015);
  Jimenez et al., "Separable Subsurface Scattering" (2015); d'Eon & Luebke, "Advanced Techniques for Realistic
  Real-Time Skin Rendering" (GPU Gems 3); Lagarde, "Water drop" series (2013).

NBA 2K27 is a trademark of its owners. This is an unofficial fan mod, not affiliated with or endorsed by them.
