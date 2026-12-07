// locate_test <NBA2K27.exe> ... - runs the plugin's variable search on game executables on disk (mapped, never run).
#include "locate.h"
#include <cstdio>

int wmain(int argc, wchar_t** argv)
{
    int bad = 0;
    for (int i = 1; i < argc; i++)
    {
        const auto m = (uintptr_t) LoadLibraryExW(argv[i], nullptr, LOAD_LIBRARY_AS_IMAGE_RESOURCE);
        int64_t delta = 0;
        const ULONGLONG t = GetTickCount64();
        const bool ok = m != 0 && LocateVars((const uint8_t*) (m & ~(uintptr_t) 0xffff), delta);
        wprintf(L"%s: %s delta 0x%llx, %llu ms\n", argv[i], ok ? L"found" : L"NOT FOUND", (long long) delta, GetTickCount64() - t);
        bad += !ok;
    }
    return bad;
}
