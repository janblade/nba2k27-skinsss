# Shader targets per game build, as DXBC digests (container hash, bytes 4..20). The plugin swaps by the same digests
# (its name table in SkinSSS.cpp). A game update that recompiles a shader changes its digest: add a new entry here.
BUILDS = {
    'Dec 2026 update (exe aedc1d23f78206b1)': dict(
        # deferred skin-tile lighting CS (3-output variants): dual-lobe specular + skin ambient
        lighting=['14931abba08d073645a781866fb7fbce', '596300e93f385b456d6dda1d0b6efe34',
                  '6b9feedaeac2b89f15c5da62d27d663f', '84dd8a9a300ae82774ac5b198696f21f',
                  'c618f496438834b66564ee5e22c8f112', 'c87793144b8ef44d7bcb6f67b61542e7',
                  '60509eac341702c8c86e68b3d3b65ae5', 'a4a0ffe3bbdfe8648f9edd5ac47c48db',
                  '91e05a79287185bf76edfb875d104a8c'],
        # EFFECT_SUBSURFACE screen-space blur CS (three twins)
        blur=['61e6dd5a9b520f8d28b92e23837d4cda', 'f12b07df778492fde0b76d07622c82a2',
              '796b4eacce554d715ed5a527c91b540a'],
        # (replay-quality PS, game-camera PS it also replaces): head, arms
        wetskin=[('1dfb2a7c452f56ab4bfefe883c657bf5', ['ba7a56a54bf76410c8a634400ff938c3']),
                 ('ff395d87adfe34dcd25fc7d0c63271b6', ['d2a73c1cb4e131a73524e0a6076c0000'])],
    ),
}
