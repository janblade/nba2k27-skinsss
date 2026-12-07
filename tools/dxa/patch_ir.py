# patch_ir.py <in.ll> <out.ll> <spec.py> [spec.py ...] - applies anchored edits to a dxc -dumpbin disassembly.
# A patch spec defines EDITS = [(anchor_regex, mode, text), ...]:
#   mode 'before' | 'after' : insert text lines (named SSA values only, e.g. %tr.x) before/after the single line
#                             matching anchor_regex
#   mode 'rename'          : the anchor line "%N = rhs" becomes "%<text> = rhs" (text = new name without %), so a
#                             later inserted line can define %N again in the same position (numbering stays valid)
# Each anchor must match exactly one line; otherwise the patch fails (PatchError). Comment lines and the disassembly
# header (lines starting with ';') are dropped from the output, so dxa only sees IR.
import re, runpy, sys


class PatchError(Exception):
    pass


def strip_comments(lines):
    return [l for l in lines if not l.lstrip().startswith(';')]


def apply(lines, edits, name='spec'):
    lines = list(lines)
    for anchor, mode, text in edits:
        rx = re.compile(anchor)
        hits = [i for i, l in enumerate(lines) if rx.search(l)]
        if len(hits) != 1:
            raise PatchError(f'{name}: anchor {anchor!r}: {len(hits)} matches (need exactly 1)')
        i = hits[0]
        if mode == 'rename':
            m = re.match(r'(\s*)(%\d+) = (.*)', lines[i])
            if not m:
                raise PatchError(f'{name}: anchor {anchor!r}: not an SSA definition')
            lines[i] = f'{m.group(1)}%{text} = {m.group(3)}'
        elif mode == 'sub':                          # re.sub(anchor, text) on the anchor line (groups allowed)
            lines[i] = rx.sub(text, lines[i])
        elif mode == 'replace':                      # replace the anchor line with text lines
            lines[i:i + 1] = ['  ' + t.strip() for t in text.strip().splitlines() if t.strip()]
        elif mode in ('before', 'after'):
            new = ['  ' + t.strip() for t in text.strip().splitlines() if t.strip()]
            j = i + 1 if mode == 'after' else i
            lines[j:j] = new
        else:
            raise PatchError(f'{name}: unknown mode {mode!r}')
    return lines


def load_edits(spec):
    return runpy.run_path(spec)['EDITS']


if __name__ == '__main__':
    src, dst, *specs = sys.argv[1:]
    lines = open(src, encoding='utf-8-sig').read().splitlines()
    n = 0
    for s in specs:
        e = load_edits(s)
        lines = apply(lines, e, s)
        n += len(e)
    open(dst, 'w', encoding='utf-8', newline='\n').write('\n'.join(strip_comments(lines)) + '\n')
    print(f'{n} edits applied -> {dst}')
