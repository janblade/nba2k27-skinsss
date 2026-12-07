// Finds the game's scattering variables in an NBA2K27.exe build the plugin doesn't know (read-only).
// Each variable has a setter ('vmovss [rip+d], xmm0; ret' or 'mov [rip+d], cl; ret') right before code that loads the
// variable's name hash ('mov edx, <hash>'). The hashes don't change between builds. Strict: every variable must be found
// exactly once, and all must have moved by the same distance; otherwise nothing is used.
#pragma once
#include <windows.h>
#include <cstdint>
#include <cstring>

struct LocVar
{
    uint32_t hash;
    uint32_t rva;        // in build 38168b6b95ebfe81
};
inline constexpr LocVar kLocVars[] = {
    { 0x06b7f057, 0xa495779 },   // EnableScreenSpace
    { 0x15fe366c, 0xa495799 },   // DisableScatterInFastMode
    { 0x44159b08, 0xa4957bc },   // ScatterDistance
    { 0x4105d676, 0xa4957e4 },   // Samplecount
    { 0x3052f5b3, 0xa495809 },   // RotateSamplesPerFrame
    { 0x16296701, 0xa49582c },   // ScatterAmount
    { 0xb9c3918a, 0xa495854 },   // GreenScatterScale
    { 0x439d774b, 0xa49587c },   // BlueScatterScale
    { 0xefc023a6, 0xa4958a4 },   // PrePostAlbedoMix
    { 0x4b41d56f, 0xa4958cc },   // DistanceFalloffStart
    { 0xa1a3444a, 0xa4958f4 },   // DistanceFalloffLength
    { 0x388ecc21, 0xa495919 },   // UseLODs
    { 0x5ff16540, 0xa49593c },   // LODFactor
    { 0xe58549eb, 0xa495964 },   // EyeCausticsIntensity
    { 0xb20f1e01, 0xa495989 },   // UseWhiteAlbedo
};

inline bool LocateVars(const uint8_t* base, int64_t& delta)
{
    constexpr int kN = sizeof(kLocVars) / sizeof(kLocVars[0]);
    constexpr ptrdiff_t kBack = 0x70;
    const auto* nt = (const IMAGE_NT_HEADERS64*) (base + ((const IMAGE_DOS_HEADER*) base)->e_lfanew);
    const auto* sec = IMAGE_FIRST_SECTION(nt);
    if (std::memcmp(sec->Name, ".text", 6) != 0 || sec->Misc.VirtualSize < 0x1000)
        return false;
    const uint8_t* begin = base + sec->VirtualAddress;
    const uint8_t* end = begin + sec->Misc.VirtualSize - 5;
    int found[kN] {};
    int64_t moved[kN] {};
    for (const uint8_t* p = begin + kBack; p < end && (p = (const uint8_t*) std::memchr(p, 0xba, end - p)) != nullptr; p++)
    {
        uint32_t hash;
        std::memcpy(&hash, p + 1, 4);
        for (int i = 0; i < kN; i++)
        {
            if (hash != kLocVars[i].hash)
                continue;
            for (const uint8_t* q = p - kBack; q + 9 <= p; q++)
            {
                const int op = q[0] == 0xc5 && q[1] == 0xfa && q[2] == 0x11 && q[3] == 0x05 ? 4 : q[0] == 0x88 && q[1] == 0x0d ? 2 : 0;
                if (op == 0 || q[op + 4] != 0xc3)
                    continue;
                int32_t disp;
                std::memcpy(&disp, q + op, 4);
                moved[i] = (q + op + 4 - base) + (int64_t) disp - kLocVars[i].rva;
                found[i]++;
            }
        }
    }
    for (int i = 0; i < kN; i++)
        if (found[i] != 1 || moved[i] != moved[0])
            return false;
    const int64_t first = kLocVars[0].rva + moved[0], last = kLocVars[kN - 1].rva + moved[0];
    if (first < 0x1000 || last + 16 > (int64_t) nt->OptionalHeader.SizeOfImage)
        return false;
    delta = moved[0];
    return true;
}
