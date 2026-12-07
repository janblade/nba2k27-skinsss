# live.py [NAME VALUE ...] - read (no args) or set the NBA 2K27 EFFECT_SUBSURFACE post-effect variables in the running
# game, for live tests next to SkinSSS.asi. Same build check as the plugin (exe sha 38168b6b95ebfe81 records).
# Note: SkinSSS.asi rewrites every variable it forces (not "game") every 50 ms; set those in SkinSSS.ini instead.
import ctypes, ctypes.wintypes as W, struct, sys

VARS = {  # name: (rva, is_bool)
    'EnableScreenSpace': (0xa495779, 1), 'DisableScatterInFastMode': (0xa495799, 1), 'ScatterDistance': (0xa4957bc, 0),
    'Samplecount': (0xa4957e4, 0), 'RotateSamplesPerFrame': (0xa495809, 1), 'ScatterAmount': (0xa49582c, 0),
    'GreenScatterScale': (0xa495854, 0), 'BlueScatterScale': (0xa49587c, 0), 'PrePostAlbedoMix': (0xa4958a4, 0),
    'DistanceFalloffStart': (0xa4958cc, 0), 'DistanceFalloffLength': (0xa4958f4, 0), 'UseLODs': (0xa495919, 1),
    'LODFactor': (0xa49593c, 0), 'EyeCausticsIntensity': (0xa495964, 0), 'UseWhiteAlbedo': (0xa495989, 1),
    'ShowLODs': (None, 1), 'DebugOutputLOD': (None, 0), 'UseIndirectDraw': (None, 1),
}
k32, psapi = ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('psapi')


def find_pid(name='NBA2K27.exe'):
    arr = (W.DWORD * 4096)()
    got = W.DWORD()
    psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(got))
    for pid in arr[:got.value // 4]:
        h = k32.OpenProcess(0x0410, False, pid)
        if not h:
            continue
        buf = ctypes.create_unicode_buffer(260)
        psapi.GetModuleBaseNameW(h, None, buf, 260)
        k32.CloseHandle(h)
        if buf.value.lower() == name.lower():
            return pid
    sys.exit('NBA2K27.exe not running')


pid = find_pid()
h = k32.OpenProcess(0x0438, False, pid)  # VM_READ | VM_WRITE | VM_OPERATION | QUERY_INFORMATION
mods = (ctypes.c_void_p * 1)()
psapi.EnumProcessModules(h, mods, ctypes.sizeof(mods), ctypes.byref(W.DWORD()))
base = mods[0]


def rd(addr, n):
    b = ctypes.create_string_buffer(n)
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(addr), b, n, None):
        sys.exit(f'read failed at {addr:#x}')
    return b.raw


def wr(addr, data):
    if not k32.WriteProcessMemory(h, ctypes.c_void_p(addr), data, len(data), None):
        sys.exit(f'write failed at {addr:#x} ({ctypes.get_last_error()})')


if struct.unpack('<f', rd(base + 0xa4957c0, 4))[0] != struct.unpack('<f', struct.pack('<f', 0.7))[0] or \
        struct.unpack('<f', rd(base + 0xa495968, 4))[0] != 2.0:
    sys.exit('build check failed: not the analysed NBA2K27.exe')


def get(n):
    rva, isb = VARS[n]
    return rd(base + rva, 1)[0] if isb else round(struct.unpack('<f', rd(base + rva, 4))[0], 4)


args = sys.argv[1:]
for n, v in zip(args[::2], args[1::2]):
    if n not in VARS or VARS[n][0] is None:
        sys.exit(f'unknown variable {n}')
    rva, isb = VARS[n]
    wr(base + rva, bytes([1 if float(v) else 0]) if isb else struct.pack('<f', float(v)))
    print(f'set {n} = {v}')
for n, (rva, _) in VARS.items():
    if rva is not None:
        print(f'  {n:26} {get(n)}')
