# lbg_patch: skin shader patcher for NBA 2K27 `localbuildglobal.iff`

`localbuildglobal.iff` is a plain zip with stored entries. The skin pixel shaders are `PS.<16hex>.shader`
entries, and each one is a signed DXBC container holding DXIL. This tool swaps the target entries for our patched
builds and copies every other entry byte for byte.

## Use (game closed)

```
cd J:\DEV\GTAVI\_skin-sss\tools\lbg_patch
python -I lbg_patch.py status                 # which targets are in mods\localbuildglobal.iff, and whether patched
python -I lbg_patch.py build                  # mods copy -> H:\Temp\skin-sss\lbg_patch\out\localbuildglobal.iff
python -I lbg_patch.py install                # backs up mods\localbuildglobal.iff to ...\lbg_patch\backup, copies out
python -I lbg_patch.py restore [backup.iff]   # puts the latest (or given) backup back
```

- `build --iff X` patches another source, for example a fresh copy from a new ArenaLight export.
- `--only NAME,...` limits the run to some targets.
- `--partial` writes the file even if some targets fail.
- `dxc` and `dxv` must be on PATH (the winget DirectX Shader Compiler).
- Input defaults to the `mods\` copy, so ArenaLight's own edits are kept.
- Shaders the tool already patched are detected by sha256 (`WORK\patched.json`) and skipped.

## Pipeline per shader

1. `dxc -dumpbin` turns the entry into LLVM IR text.
2. The patch specs listed in `manifest.py` are applied in order, using `tools/dxa/patch_ir.py`:
   - anchored regex edits;
   - new values get named SSA, e.g. `%tr.*` / `%dl.*`;
   - a changed numbered value is renamed, then redefined in place.
3. `dxa` assembles the IR. It is built from DXC v1.9.2602 @21d28f727 with `tools/dxa/build_dxa.ps1`;
   `dxil.dll` is copied next to it.
4. The container is rebuilt with the original part order. The `STAT` part that dxa adds is dropped.
5. `dxv -o` validates and signs.
6. Checks:
   - SFI0, ISG1, OSG1 and PSV0 are identical to the original, so bindings and signatures are unchanged;
   - the signed container disassembles exactly like the dxa output;
   - the instruction count equals the patched IR.
7. The zip is rewritten with the same entry order, everything stored, and verified before it replaces the output.

Verified 2026-12-04: the unmodified eaa2 IR goes through dxa and comes back identical (dxv OK).

## When a new `localbuildglobal.iff` arrives (game update or new ArenaLight export)

- **Shader bytes unchanged:** `build` simply works.
- **Shader rebuilt by the game:** the anchors are SSA numbers of that exact build, so `build` stops with
  "anchor ...: N matches ... re-anchor the spec". To re-anchor:
  1. `dxc -dumpbin` the new entry.
  2. Find the same lines by their shape. Each spec's header says which values it relies on:
     - eaa2: material texture `.B`, Nsoft, L, the light colours, the diffuse products, GGX alpha `%588`, NoH².
  3. Update the numbers in the spec, or copy the spec under the new hash.
  4. Add the entry to `manifest.py`.
- **Shader name changed:** the target is reported as "not in iff". Find the live skin PS again with SkinCap
  (`tools/skincap`, S2 procedure in `study.md` section 6). This needs one game launch, and the user's OK.

Never commit output, work files or backups. They contain game-derived bytes.
