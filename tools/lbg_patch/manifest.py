# Which PS entries of localbuildglobal.iff get which patch specs (tools/dxa/patches/*.py), applied in order.
# Key = the 16-hex name of the entry PS.<name>.shader. Specs are anchored on dxc -dumpbin SSA numbers of that exact
# shader build: if a game update changes the shader, the anchors fail and lbg_patch reports it (re-anchor needed).
TARGETS = {
    'eaa28f2fe05b14a4': ['eaa2_transmission.py', 'eaa2_duallobe.py'],   # in-match skin PS, path A/B
    # 'ee41e6365f0de472': [...],   # in-match skin PS, second variant (TODO)
    # '43b5ad86682744bd', '16440f73c41ce884', '1483ab780922673e': preview variants (TODO)
}
