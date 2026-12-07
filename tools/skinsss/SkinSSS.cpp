// SkinSSS.asi - OptiScaler ASI plugin for NBA 2K27 skin. Our own tool (task nba2k27-skin-sss).
//   1. Forces the game's own screen-space subsurface scattering on and tunes it (post-effect variables, below).
//   2. "Ours" skin shading: swaps in our patched builds of a few game shaders (plugins\SkinSSS\*.mod.dxbc):
//      Burley-profile scattering blur, dual-lobe specular + skin-profile ambient in the skin-tile lighting, the
//      replay-camera head/arms shaders on the game camera, and the crowd skin shader. Live A/B in the menu card.
//
// The game ships a screen-space skin scattering pass (EFFECT_SUBSURFACE, subsurface.SCNE ScreenspaceSubsurface CS),
// but its post-effect variable DisableScatterInFastMode (default on) keeps it from running in normal play. This plugin
// writes the current value of those post-effect variables (posteffect_variables.h records: current value, then the
// default) in the game's memory, and keeps them written (every 50 ms) in case a scene resets them.
//
//   - Known builds (kBuilds): checks the settings name table prologue + its first name. Other builds: locate.h searches for
//     the variables. Both: the ScatterDistance / EyeCausticsIntensity defaults must be 0.7 / 2.0, else does nothing.
//   - Memory only, no game file changes, no calls into game code. Game values are saved first and come back when off.
//   - Controls:
//       * OptiScaler menu -> Plugins -> "Skin SSS" card (OptiScaler plugin API, plugin_sdk/optiscaler_plugin.h, MIT):
//         on/off, sliders for every look/quality value, debug view, game look, defaults, save.
//       * F6 (ToggleKey): scattering on/off for A/B (only while the game window is in front).
//       * ExtraHotkeys = 1: Ctrl+Up/Down distance, Ctrl+Left/Right strength, Ctrl+PageDown/PageUp redder/less red,
//         Ctrl+Home startup values, Ctrl+End game look, Ctrl+F6 debug view (with beeps).
//   - Settings: SkinSSS.ini next to the .asi (one key per variable, "game" = leave the game's value). Reloaded live
//     when the file changes; the card's Save and the hotkeys (1 s after the last step) write it.
//   - Debug = 1: red-test shaders (<digest>.test.dxbc), per-shader bind counts in the card and the log.
//   - SkinSSS.log next to the .asi.
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <detours.h>

#include "locate.h"
#include <atomic>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <cwctype>
#include <limits>

#include "sdk/optiscaler_plugin.h"

namespace
{
const float kLeave = std::numeric_limits<float>::quiet_NaN();

struct Var
{
    const char* name;
    uint32_t rva;   // current value
    bool isBool;    // byte; else float
    float def;      // plugin default ("F6 ultra" set of 2026-11-18 + tuning 2026-12-04); NaN = leave the game's value
};

// rva = address - 0x140000000 in NBA2K27.exe 38168b6b95ebfe81 (other builds: + Build::varDelta)
Var g_vars[] = {
    { "EnableScreenSpace", 0xa495779, true, 1.0f },
    { "DisableScatterInFastMode", 0xa495799, true, 0.0f },
    { "ScatterDistance", 0xa4957bc, false, 5.7f },          // game 0.7
    { "Samplecount", 0xa4957e4, false, 16.0f },             // game 8
    { "RotateSamplesPerFrame", 0xa495809, true, 1.0f },
    { "ScatterAmount", 0xa49582c, false, 1.89f },           // game 1.0
    { "GreenScatterScale", 0xa495854, false, kLeave },      // game 0.4
    { "BlueScatterScale", 0xa49587c, false, kLeave },       // game 0.2
    { "PrePostAlbedoMix", 0xa4958a4, false, 1.0f },         // game 0.8; 1 = all skin colour after the blur
    { "DistanceFalloffStart", 0xa4958cc, false, 50.0f },    // game 0.25: scattering fades out with distance
    { "DistanceFalloffLength", 0xa4958f4, false, 50.0f },   // game 0.25
    { "UseLODs", 0xa495919, true, 0.0f },                   // game on: fewer samples on smaller faces
    { "LODFactor", 0xa49593c, false, kLeave },              // game 0.05
    { "EyeCausticsIntensity", 0xa495964, false, kLeave },   // game 2.0
    { "UseWhiteAlbedo", 0xa495989, true, kLeave },          // debug view
};
const int kCount = sizeof(g_vars) / sizeof(g_vars[0]);
const char* kSaved[] = { "ScatterDistance", "ScatterAmount", "GreenScatterScale", "BlueScatterScale",
                         "PrePostAlbedoMix", "EyeCausticsIntensity", "Samplecount", "DistanceFalloffStart",
                         "DistanceFalloffLength", "UseLODs" };

// Shared between the worker thread and the menu card (render thread). Floats are written whole, so a reader sees an
// old or a new value; that is all the precision this needs.
volatile float g_want[kCount];
float g_game[kCount];
float g_start[kCount];   // values the ini had at startup (Ctrl+Home)
std::atomic<bool> g_on { true };
std::atomic<int> g_shaderMode { 1 };   // 0 game shader, 1 ours, 2 red test
std::atomic<bool> g_ready { false };      // build check passed, game values saved
std::atomic<bool> g_failed { false };     // build check failed
std::atomic<bool> g_saveRequest { false };
std::atomic<bool> g_dirty { false };      // changed since the last save
std::atomic<int> g_resetUnset { 0 };      // worker: variables back to "game" get the game value
bool g_enabled = true;
bool g_debug = false;        // ini Debug: red tests, bind counts, per-shader lines
bool g_extraKeys = false;    // ini ExtraHotkeys: the Ctrl+ keys
int g_key = VK_F6;
uint64_t g_base = 0;
wchar_t g_dir[MAX_PATH];
FILE* g_log = nullptr;
CRITICAL_SECTION g_logLock;

const OptiPluginApi* g_api = nullptr;
OptiPlugin* g_self = nullptr;

void Log(const char* fmt, ...)
{
    char msg[512];
    va_list a;
    va_start(a, fmt);
    vsnprintf(msg, sizeof(msg), fmt, a);
    va_end(a);
    EnterCriticalSection(&g_logLock);
    if (g_log)
    {
        SYSTEMTIME t;
        GetLocalTime(&t);
        fprintf(g_log, "%02d:%02d:%02d %s\n", t.wHour, t.wMinute, t.wSecond, msg);
        fflush(g_log);
    }
    LeaveCriticalSection(&g_logLock);
}

int VarIndex(const char* name)
{
    for (int i = 0; i < kCount; i++)
        if (std::strcmp(g_vars[i].name, name) == 0)
            return i;
    return -1;
}

bool ReadMem(uint64_t at, void* out, size_t n)
{
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), (void*) at, out, n, &got) && got == n;
}

// Supported builds. The post-effect variable block moved as a whole (same order and spacing), so one delta per build.
// Found statically: each variable's setter sits next to its name hash (mov edx, <hash>), the same in both builds.
struct Build
{
    const char* id;
    uint32_t prologue;   // settings-table function
    uint32_t leaDisp;    // disp32 of its 'lea rdx,[rip+disp]' -> "OVERALL_QUALITY"
    uint32_t varDelta;   // added to every Var rva (rvas below are the first build's)
};
const Build kBuilds[] = {
    // keep old rows: every release supports all builds before it
    { "38168b6b95ebfe81 (Aug 2026)", 0x8cb6a0, 0x8cb742, 0x0 },
    { "aedc1d23f78206b1 (Steam build 26799507)", 0x8d57f0, 0x8d5892, 0x97c50 },
    { "bc474d06ba1c7f82 (Steam build 27078097)", 0x8d5890, 0x8d5932, 0x98c50 },
};
int64_t g_varDelta = 0;
const char* g_buildId = "unknown";

bool CheckBuildAt(uint64_t base, const Build& b)
{
    static const unsigned char kPrologue[] = { 0x56, 0x57, 0x53, 0x48, 0x81, 0xec, 0xf0, 0x00, 0x00, 0x00 };
    unsigned char have[sizeof(kPrologue)] {};
    if (!ReadMem(base + b.prologue, have, sizeof(have)) || std::memcmp(have, kPrologue, sizeof(have)) != 0)
        return false;
    int32_t disp = 0;
    char name[16] {};
    if (!ReadMem(base + b.leaDisp, &disp, 4) || !ReadMem(base + b.leaDisp + 4 + (int64_t) disp, name, 15))
        return false;
    return std::memcmp(name, "OVERALL_QUALITY", 15) == 0;
}

bool CheckBuild(uint64_t base)
{
    for (const auto& b : kBuilds)
        if (CheckBuildAt(base, b))
        {
            g_varDelta = b.varDelta;
            g_buildId = b.id;
            return true;
        }
    static const bool found = LocateVars((const uint8_t*) base, g_varDelta);   // unknown build: search once
    if (found)
        g_buildId = "new to this plugin version, variables found automatically";
    return found;
}

bool CheckRecords(uint64_t base)
{
    float distanceDefault = 0, causticsDefault = 0;   // default = the float after the current value
    return ReadMem(base + g_varDelta + 0xa4957c0, &distanceDefault, 4) &&
           ReadMem(base + g_varDelta + 0xa495968, &causticsDefault, 4) && distanceDefault == 0.7f && causticsDefault == 2.0f;
}

float Get(const Var& v)
{
    if (v.isBool)
        return *(volatile uint8_t*) (g_base + g_varDelta + v.rva) ? 1.0f : 0.0f;
    return *(volatile float*) (g_base + g_varDelta + v.rva);
}

void Set(const Var& v, float value)
{
    if (v.isBool)
    {
        const uint8_t b = value != 0.0f ? 1 : 0;
        if (*(volatile uint8_t*) (g_base + g_varDelta + v.rva) != b)
            *(volatile uint8_t*) (g_base + g_varDelta + v.rva) = b;
    }
    else if (*(volatile float*) (g_base + g_varDelta + v.rva) != value)
        *(volatile float*) (g_base + g_varDelta + v.rva) = value;
}

// the value in effect when on: ours, or the game's for "leave"
float Current(int i) { return std::isnan(g_want[i]) ? g_game[i] : g_want[i]; }

void IniPath(wchar_t* out) { swprintf(out, MAX_PATH, L"%sSkinSSS.ini", g_dir); }

void LoadIni()
{
    wchar_t ini[MAX_PATH];
    IniPath(ini);
    g_enabled = GetPrivateProfileIntW(L"SkinSSS", L"Enabled", 1, ini) != 0;
    g_key = (int) GetPrivateProfileIntW(L"SkinSSS", L"ToggleKey", VK_F6, ini);
    g_debug = GetPrivateProfileIntW(L"SkinSSS", L"Debug", 0, ini) != 0;
    g_extraKeys = GetPrivateProfileIntW(L"SkinSSS", L"ExtraHotkeys", 0, ini) != 0;
    for (int i = 0; i < kCount; i++)
    {
        wchar_t key[64], val[64];
        swprintf(key, 64, L"%hs", g_vars[i].name);
        GetPrivateProfileStringW(L"SkinSSS", key, L"", val, 64, ini);
        float want = g_vars[i].def;
        if (wchar_t* c = wcschr(val, L';'))   // inline comment
            *c = 0;
        for (int n = (int) wcslen(val); n > 0 && iswspace(val[n - 1]); n--)
            val[n - 1] = 0;
        if (val[0] != 0)
        {
            if (_wcsicmp(val, L"game") == 0)
                want = kLeave;
            else
            {
                wchar_t* end = nullptr;
                const float f = wcstof(val, &end);
                if (end != val)
                    want = f;
                else
                    Log("ini: %s = '%ls' not a number, plugin default kept", g_vars[i].name, val);
            }
        }
        g_want[i] = want;
    }
}

void SaveIni()
{
    wchar_t ini[MAX_PATH];
    IniPath(ini);
    for (const char* n : kSaved)
    {
        const int i = VarIndex(n);
        wchar_t key[64], val[64];
        swprintf(key, 64, L"%hs", n);
        if (std::isnan(g_want[i]))
            swprintf(val, 64, L"game");
        else
            swprintf(val, 64, L"%.3g", (double) g_want[i]);
        WritePrivateProfileStringW(L"SkinSSS", key, val, ini);
    }
    WritePrivateProfileStringW(L"SkinSSS", L"Enabled", g_on ? L"1" : L"0", ini);
    WritePrivateProfileStringW(L"SkinSSS", L"ShaderMode", g_shaderMode == 0 ? L"0" : g_shaderMode == 2 ? L"2" : L"1",
                               ini);
    g_dirty = false;
    Log("saved: on %d distance %.3g amount %.3g green %.3g blue %.3g", g_on ? 1 : 0,
        Current(VarIndex("ScatterDistance")), Current(VarIndex("ScatterAmount")),
        Current(VarIndex("GreenScatterScale")), Current(VarIndex("BlueScatterScale")));
}

FILETIME IniTime()
{
    wchar_t ini[MAX_PATH];
    IniPath(ini);
    WIN32_FILE_ATTRIBUTE_DATA a {};
    if (!GetFileAttributesExW(ini, GetFileExInfoStandard, &a))
        return FILETIME {};
    return a.ftLastWriteTime;
}

void LogValues(const char* when)
{
    Log("%s:", when);
    for (const Var& v : g_vars)
        Log("  %-26s %g", v.name, Get(v));
}

void Apply(bool on)
{
    for (int i = 0; i < kCount; i++)
    {
        const float v = on ? g_want[i] : g_game[i];
        if (!std::isnan(v))
            Set(g_vars[i], v);
    }
}

void SetWant(const char* name, float value)
{
    g_want[VarIndex(name)] = value;
    g_on = true;
    g_dirty = true;
}

bool GameInFront()
{
    DWORD pid = 0;
    GetWindowThreadProcessId(GetForegroundWindow(), &pid);
    return pid == GetCurrentProcessId();
}

// --- hotkeys (Ctrl + key; only while the game window is in front) -----------------------------------------------------
struct Ctl
{
    int vk;
    const char* var;
    float step, lo, hi;
    const char* var2;   // second variable moved with it (step2), or null
    float step2;
};
const Ctl kCtls[] = {
    { VK_UP, "ScatterDistance", 0.1f, 0.1f, 10.0f, nullptr, 0 },
    { VK_DOWN, "ScatterDistance", -0.1f, 0.1f, 10.0f, nullptr, 0 },
    { VK_RIGHT, "ScatterAmount", 0.1f, 0.0f, 4.0f, nullptr, 0 },
    { VK_LEFT, "ScatterAmount", -0.1f, 0.0f, 4.0f, nullptr, 0 },
    { VK_NEXT, "GreenScatterScale", -0.05f, 0.05f, 1.0f, "BlueScatterScale", -0.025f },
    { VK_PRIOR, "GreenScatterScale", 0.05f, 0.05f, 1.0f, "BlueScatterScale", 0.025f },
};
const int kCtlCount = sizeof(kCtls) / sizeof(kCtls[0]);
const char* kLook[] = { "ScatterDistance", "ScatterAmount", "GreenScatterScale", "BlueScatterScale" };

float Clamp(float v, float lo, float hi) { return std::round(std::fmin(hi, std::fmax(lo, v)) * 1000.0f) / 1000.0f; }

void GameLook()
{
    for (const char* n : kLook)
        SetWant(n, g_game[VarIndex(n)]);
}

void Defaults()   // plugin defaults (built in), not the ini
{
    for (int i = 0; i < kCount; i++)
        g_want[i] = g_vars[i].def;
    g_resetUnset = 1;
    g_on = true;
    g_dirty = true;
}

// --- shader swap ------------------------------------------------------------------------------------------------------
// Our patched builds of the game's skin pixel shaders, from plugins\SkinSSS\<orig digest>.mod.dxbc (and .test.dxbc =
// the same + red tint, to prove the swap is live). The digest is bytes 4..19 of the game's own DXBC container. When the
// game creates a graphics PSO with a matching PS, we create it three times (game shader / ours / red test) and give
// the game ours; SetPipelineState then binds the one the card selects, so A/B works live.
// Files are game-derived (our patch applied to the game's shader): they stay in the game folder, never in a repo.
struct Repl
{
    uint8_t digest[16];
    char name[40];
    void* mod = nullptr;
    size_t modLen = 0;
    void* test = nullptr;
    size_t testLen = 0;
    std::atomic<int> created { 0 };
    std::atomic<long long> binds { 0 };   // SetPipelineState calls with one of its PSOs
};
const int kRepls = 192;
Repl g_repl[kRepls];
int g_replCount = 0;

struct Trio
{
    ID3D12PipelineState* given;   // what the game holds: the startup mode's PSO
    ID3D12PipelineState* pso[3];  // game shader, ours, red test (null if that one failed)
    Repl* repl;
};
const int kTrios = 512;
Trio g_trio[kTrios];
std::atomic<int> g_trioCount { 0 };
SRWLOCK g_trioLock = SRWLOCK_INIT;
// open-addressing map: PSO the game holds -> trio (4x the trios, so probes stay short)
const unsigned kMapBits = 11, kMapSize = 1u << kMapBits;
struct Slot
{
    ID3D12PipelineState* key;
    Trio* trio;
};
Slot g_map[kMapSize];

unsigned Hash(const void* p) { return (unsigned) (((uintptr_t) p >> 4) * 0x9E3779B97F4A7C15ull >> (64 - kMapBits)); }

void MapInsert(Trio* t)   // caller holds g_trioLock exclusive
{
    for (unsigned h = Hash(t->given);; h = (h + 1) & (kMapSize - 1))
        if (!g_map[h].key)
        {
            g_map[h] = { t->given, t };
            return;
        }
}

Trio* MapFind(const ID3D12PipelineState* p)   // caller holds g_trioLock shared
{
    for (unsigned h = Hash(p);; h = (h + 1) & (kMapSize - 1))
    {
        if (g_map[h].key == p)
            return g_map[h].trio;
        if (!g_map[h].key)
            return nullptr;
    }
}

void AddTrio(ID3D12PipelineState* given, ID3D12PipelineState* orig, ID3D12PipelineState* mod,
             ID3D12PipelineState* test, Repl* r)
{
    AcquireSRWLockExclusive(&g_trioLock);
    Trio& t = g_trio[g_trioCount];
    t = { given, { orig, mod, test }, r };
    MapInsert(&t);
    g_trioCount++;
    ReleaseSRWLockExclusive(&g_trioLock);
}
std::atomic<int> g_swapFailed { 0 };
bool g_hooksOk = false;

const char* GameName(const uint8_t* dg)
{
    static const struct { const char* hex; const char* name; } kNames[] = {
        // Aug 2026 build
        { "431f39ff17f616683f36a755d1f1e749", "crowd skin (transmission, dual-lobe)" },
        { "5eb3b2c241a650e4f90aa1d477cbb872", "head: replay-camera shader, wet skin" },
        { "d3e41a444fa82932bdabe0b5536559a3", "arms: replay-camera shader, wet skin" },
        { "b2d134a13ac72bf00d1444f9f5d99708", "head (replay): wet skin" },
        { "21062a146ac81c1205043917a5ec0f92", "arms (replay): wet skin" },
        // Dec 2026 update (head / arms recompiled; crowd skin rewritten, not ported yet)
        { "ba7a56a54bf76410c8a634400ff938c3", "head: replay-camera shader, wet skin" },
        { "d2a73c1cb4e131a73524e0a6076c0000", "arms: replay-camera shader, wet skin" },
        { "1dfb2a7c452f56ab4bfefe883c657bf5", "head (replay): wet skin" },
        { "ff395d87adfe34dcd25fc7d0c63271b6", "arms (replay): wet skin" },
        { "61e6dd5a9b520f8d28b92e23837d4cda", "scattering blur A (Burley)" },
        { "f12b07df778492fde0b76d07622c82a2", "scattering blur B (Burley)" },
        { "796b4eacce554d715ed5a527c91b540a", "scattering blur C (Burley)" },
        { "14931abba08d073645a781866fb7fbce", "skin lighting R1 (replay)" },
        { "596300e93f385b456d6dda1d0b6efe34", "skin lighting R2 (replay)" },
        { "6b9feedaeac2b89f15c5da62d27d663f", "skin lighting R3 (replay)" },
        { "84dd8a9a300ae82774ac5b198696f21f", "skin lighting R4 (replay)" },
        { "c618f496438834b66564ee5e22c8f112", "skin lighting R5 (replay)" },
        { "c87793144b8ef44d7bcb6f67b61542e7", "skin lighting R6 (replay)" },
        { "60509eac341702c8c86e68b3d3b65ae5", "skin lighting G1 (game cam)" },
        { "a4a0ffe3bbdfe8648f9edd5ac47c48db", "skin lighting G2 (game cam)" },
        { "91e05a79287185bf76edfb875d104a8c", "skin lighting G3 (game cam)" },
    };
    char hex[33];
    for (int i = 0; i < 16; i++)
        snprintf(hex + 2 * i, 3, "%02x", dg[i]);
    for (const auto& k : kNames)
        if (std::strcmp(k.hex, hex) == 0)
            return k.name;
    return nullptr;
}

void LoadRepl()
{
    wchar_t pat[MAX_PATH];
    swprintf(pat, MAX_PATH, L"%sSkinSSS\\*.mod.dxbc", g_dir);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE)
    {
        Log("shader swap: no plugins\\SkinSSS\\*.mod.dxbc");
        return;
    }
    auto readAll = [](const wchar_t* path, void** data, size_t* len) {
        HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
        if (f == INVALID_HANDLE_VALUE)
            return false;
        LARGE_INTEGER sz {};
        GetFileSizeEx(f, &sz);
        void* buf = std::malloc((size_t) sz.QuadPart);
        DWORD got = 0;
        const bool ok = buf && ReadFile(f, buf, (DWORD) sz.QuadPart, &got, nullptr) && got == sz.QuadPart && got > 32 &&
                        std::memcmp(buf, "DXBC", 4) == 0;
        CloseHandle(f);
        if (!ok)
        {
            std::free(buf);
            return false;
        }
        *data = buf;
        *len = got;
        return true;
    };
    do
    {
        if (g_replCount >= kRepls || wcslen(fd.cFileName) < 32)
            continue;
        Repl& r = g_repl[g_replCount];
        bool hexOk = true;
        for (int i = 0; i < 16 && hexOk; i++)
        {
            wchar_t hx[3] = { fd.cFileName[2 * i], fd.cFileName[2 * i + 1], 0 };
            wchar_t* e = nullptr;
            r.digest[i] = (uint8_t) wcstoul(hx, &e, 16);
            hexOk = e == hx + 2;
        }
        if (!hexOk)
            continue;
        snprintf(r.name, sizeof(r.name), "%.32ls", fd.cFileName);
        if (const char* gn = GameName(r.digest))
            snprintf(r.name, sizeof(r.name), "%s", gn);
        wchar_t path[MAX_PATH];
        swprintf(path, MAX_PATH, L"%sSkinSSS\\%s", g_dir, fd.cFileName);
        if (!readAll(path, &r.mod, &r.modLen))
        {
            Log("shader swap: %ls unreadable or not DXBC, skipped", fd.cFileName);
            continue;
        }
        if (g_debug)
        {
            swprintf(path, MAX_PATH, L"%sSkinSSS\\%.32s.test.dxbc", g_dir, fd.cFileName);
            readAll(path, &r.test, &r.testLen);
        }
        Log("shader swap: %s (%zu B, red test %s)", r.name, r.modLen, r.test ? "yes" : "no");
        g_replCount++;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
}

Repl* FindRepl(const D3D12_SHADER_BYTECODE& bc)
{
    if (!bc.pShaderBytecode || bc.BytecodeLength < 32)
        return nullptr;
    const uint8_t* p = (const uint8_t*) bc.pShaderBytecode;
    if (std::memcmp(p, "DXBC", 4) != 0)
        return nullptr;
    for (int i = 0; i < g_replCount; i++)
        if (std::memcmp(p + 4, g_repl[i].digest, 16) == 0)
            return &g_repl[i];
    return nullptr;
}

using CreateGpsoFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device*, const D3D12_GRAPHICS_PIPELINE_STATE_DESC*, REFIID, void**);
using SetPsoFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, ID3D12PipelineState*);
using CreateCpsoFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device*, const D3D12_COMPUTE_PIPELINE_STATE_DESC*, REFIID, void**);
CreateCpsoFn o_createCpso = nullptr;
CreateGpsoFn o_createGpso = nullptr;
SetPsoFn o_setPso = nullptr;

HRESULT STDMETHODCALLTYPE H_CreateGpso(ID3D12Device* dv, const D3D12_GRAPHICS_PIPELINE_STATE_DESC* d, REFIID riid,
                                       void** out)
{
    Repl* r = (d && out && riid == __uuidof(ID3D12PipelineState)) ? FindRepl(d->PS) : nullptr;
    if (!r || g_trioCount >= kTrios)
        return o_createGpso(dv, d, riid, out);

    D3D12_GRAPHICS_PIPELINE_STATE_DESC m = *d;
    m.CachedPSO = {};   // a cached blob belongs to the game's shader
    ID3D12PipelineState *orig = nullptr, *mod = nullptr, *test = nullptr;
    const HRESULT hrOrig = o_createGpso(dv, d, riid, (void**) &orig);
    if (FAILED(hrOrig))
        return hrOrig;   // the game's own create failed: give it that result untouched
    m.PS = { r->mod, r->modLen };
    const HRESULT hrMod = o_createGpso(dv, &m, riid, (void**) &mod);
    if (r->test)
    {
        m.PS = { r->test, r->testLen };
        o_createGpso(dv, &m, riid, (void**) &test);
    }
    if (FAILED(hrMod) || !mod)
    {
        g_swapFailed++;
        Log("shader swap: %s our PSO FAILED hr=%08lx, game shader kept", r->name, (unsigned long) hrMod);
        if (test)
            test->Release();
        *out = orig;
        return hrOrig;
    }
    // the game gets the PSO of the current mode; SetPipelineState swaps it when the mode changes later
    ID3D12PipelineState* all[3] = { orig, mod, test };
    const int mode = g_shaderMode;
    ID3D12PipelineState* given = all[mode] ? all[mode] : mod;
    given->AddRef();   // the game's ref; ours stay in the trio, so no address is reused while we map it
    AddTrio(given, orig, mod, test, r);
    const int n = ++r->created;
    Log("shader swap: %s pipeline #%d (game %p, ours %p, test %p), game gets mode %d", r->name, n, (void*) orig,
        (void*) mod, (void*) test, mode);
    *out = given;
    return S_OK;
}

// same for compute pipelines (NBA's deferred skin lighting runs in compute shaders)
HRESULT STDMETHODCALLTYPE H_CreateCpso(ID3D12Device* dv, const D3D12_COMPUTE_PIPELINE_STATE_DESC* d, REFIID riid,
                                       void** out)
{
    Repl* r = (d && out && riid == __uuidof(ID3D12PipelineState)) ? FindRepl(d->CS) : nullptr;
    if (!r || g_trioCount >= kTrios)
        return o_createCpso(dv, d, riid, out);
    D3D12_COMPUTE_PIPELINE_STATE_DESC m = *d;
    m.CachedPSO = {};
    ID3D12PipelineState *orig = nullptr, *mod = nullptr, *test = nullptr;
    const HRESULT hrOrig = o_createCpso(dv, d, riid, (void**) &orig);
    if (FAILED(hrOrig))
        return hrOrig;
    m.CS = { r->mod, r->modLen };
    const HRESULT hrMod = o_createCpso(dv, &m, riid, (void**) &mod);
    if (r->test)
    {
        m.CS = { r->test, r->testLen };
        o_createCpso(dv, &m, riid, (void**) &test);
    }
    if (FAILED(hrMod) || !mod)
    {
        g_swapFailed++;
        Log("shader swap: %s our compute PSO FAILED hr=%08lx, game shader kept", r->name, (unsigned long) hrMod);
        if (test)
            test->Release();
        *out = orig;
        return hrOrig;
    }
    ID3D12PipelineState* all[3] = { orig, mod, test };
    const int mode = g_shaderMode;
    ID3D12PipelineState* given = all[mode] ? all[mode] : mod;
    given->AddRef();
    AddTrio(given, orig, mod, test, r);
    const int n = ++r->created;
    Log("shader swap: %s compute pipeline #%d (game %p, ours %p, test %p), game gets mode %d", r->name, n, (void*) orig,
        (void*) mod, (void*) test, mode);
    *out = given;
    return S_OK;
}

void STDMETHODCALLTYPE H_SetPso(ID3D12GraphicsCommandList* l, ID3D12PipelineState* p)
{
    if (p && g_trioCount > 0)
    {
        const int mode = g_shaderMode;
        AcquireSRWLockShared(&g_trioLock);
        if (Trio* t = MapFind(p))
        {
            if (g_debug)
                t->repl->binds++;
            if (t->pso[mode])
                p = t->pso[mode];
        }
        ReleaseSRWLockShared(&g_trioLock);
    }
    o_setPso(l, p);
}

bool DetourOne(void* impl, void* hook, void** orig, const char* what)
{
    *orig = impl;
    DetourTransactionBegin();
    DetourUpdateThread(GetCurrentThread());
    DetourAttach(orig, hook);
    const LONG err = DetourTransactionCommit();
    Log("shader swap: detoured %s (%s)", what, err == NO_ERROR ? "ok" : "FAILED");
    if (err != NO_ERROR)
        *orig = nullptr;
    return err == NO_ERROR;
}

// Hooks the implementations behind the vtables of a temporary device and command list (same as SkinCap).
bool InstallSwapHooks()
{
    IDXGIFactory6* factory = nullptr;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory))))
        return false;
    ID3D12Device* dev = nullptr;
    IDXGIAdapter1* ad = nullptr;
    for (UINT i = 0; !dev && factory->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                                                                 IID_PPV_ARGS(&ad)) != DXGI_ERROR_NOT_FOUND;
         ++i)
    {
        DXGI_ADAPTER_DESC1 dd {};
        ad->GetDesc1(&dd);
        if (!(dd.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))
            D3D12CreateDevice(ad, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&dev));
        ad->Release();
    }
    factory->Release();
    if (!dev)
    {
        Log("shader swap: no D3D12 device, not hooking");
        return false;
    }
    bool ok = DetourOne((*reinterpret_cast<void***>(dev))[10], (void*) &H_CreateGpso, (void**) &o_createGpso,
                        "Device::CreateGraphicsPipelineState");
    ok = DetourOne((*reinterpret_cast<void***>(dev))[11], (void*) &H_CreateCpso, (void**) &o_createCpso,
                   "Device::CreateComputePipelineState") && ok;
    ID3D12CommandAllocator* a = nullptr;
    ID3D12GraphicsCommandList* l = nullptr;
    if (SUCCEEDED(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&a))) &&
        SUCCEEDED(dev->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, a, nullptr, IID_PPV_ARGS(&l))))
    {
        ok = DetourOne((*reinterpret_cast<void***>(l))[25], (void*) &H_SetPso, (void**) &o_setPso,
                       "List::SetPipelineState") && ok;
        l->Close();
    }
    if (l)
        l->Release();
    if (a)
        a->Release();
    // the device is not released: its implementations stay detoured for the life of the process
    return ok;
}

// --- OptiScaler menu card ---------------------------------------------------------------------------------------------
bool SliderVar(const char* label, const char* var, float lo, float hi, const char* fmt, const char* tip)
{
    const int i = VarIndex(var);
    float v = Current(i);
    const bool changed = g_api->SliderFloat(label, &v, lo, hi, fmt);
    if (changed)
        SetWant(var, v);
    if (tip)
        g_api->ItemTooltip(tip);
    return changed;
}

void DrawCard(void*)
{
    const OptiPluginApi* a = g_api;
    if (g_failed)
    {
        a->TextColored(1.0f, 0.4f, 0.3f, 1.0f, "Scattering not active: this game version is too new for the plugin. Check for a SkinSSS update.");
        return;
    }
    if (!g_ready)
    {
        a->TextDisabled("Waiting for the game...");
        return;
    }

    bool on = g_on;
    if (a->Checkbox("Screen-space skin scattering", &on))
    {
        g_on = on;
        g_dirty = true;
        Log("card: %s", on ? "ON" : "game values");
    }
    a->ItemTooltip("Turns on NBA's screen-space subsurface scattering pass, which the game keeps off\n"
                   "(DisableScatterInFastMode). Off = the game's own values. Hotkey: F6");

    a->Disabled(!on);
    a->Section("Look");
    SliderVar("Scatter distance", "ScatterDistance", 0.1f, 10.0f, "%.2f",
              "How far light spreads under the skin (blur radius). Game 0.7");
    SliderVar("Strength", "ScatterAmount", 0.0f, 4.0f, "%.2f", "How much of the scattered light is used. Game 1.0");
    SliderVar("Green spread", "GreenScatterScale", 0.05f, 1.0f, "%.2f",
              "Ours: green scatter width relative to red (Game shader: green blend amount).\n"
              "Lower = redder edges. Game 0.4");
    SliderVar("Blue spread", "BlueScatterScale", 0.02f, 1.0f, "%.2f",
              "Ours: blue scatter width relative to red (Game shader: blue blend amount). Game 0.2");
    SliderVar("Pre/post albedo mix", "PrePostAlbedoMix", 0.0f, 1.0f, "%.2f",
              "Share of the skin colour applied after the blur.\n1 = all after: pores, freckles and stubble stay sharp. Game 0.8");
    SliderVar("Eye caustics", "EyeCausticsIntensity", 0.0f, 4.0f, "%.2f", "Light focused through the eye. Game 2.0");

    a->Section("Quality");
    {
        const int i = VarIndex("Samplecount");
        int32_t s = (int32_t) Current(i);
        if (a->SliderInt("Samples", &s, 4, 32, nullptr))
            SetWant("Samplecount", (float) s);
        a->ItemTooltip("Samples per pixel. Game 8. More = smoother, costs GPU time");
    }
    {
        bool fade = Current(VarIndex("DistanceFalloffStart")) < 10.0f;
        if (a->Checkbox("Fade out with distance (game)", &fade))
        {
            SetWant("DistanceFalloffStart", fade ? g_game[VarIndex("DistanceFalloffStart")] : 50.0f);
            SetWant("DistanceFalloffLength", fade ? g_game[VarIndex("DistanceFalloffLength")] : 50.0f);
        }
        a->ItemTooltip("Game: the scattering fades out from 0.25 to 0.5 (camera distance).\nOff = scattering at any distance");
    }
    {
        bool lods = Current(VarIndex("UseLODs")) != 0.0f;
        if (a->Checkbox("Fewer samples on small faces (game LODs)", &lods))
            SetWant("UseLODs", lods ? 1.0f : 0.0f);
    }

    a->Section("Debug");
    {
        const int i = VarIndex("UseWhiteAlbedo");
        bool white = Current(i) != 0.0f;
        if (a->Checkbox("Show scattering only (white skin)", &white))
            g_want[i] = white ? 1.0f : 0.0f;   // not saved
        a->ItemTooltip("Skin without its colour: shows what the scattering pass adds.");
    }
    a->Disabled(false);

    a->Section("Skin shading");
    if (!g_hooksOk)
        a->TextDisabled(g_replCount == 0 ? "No shader files in plugins\\SkinSSS" : "Hooks not installed (see SkinSSS.log)");
    else
    {
        static const char* const modes[] = { "Game shader", "Ours", "Red test (debug)" };
        int32_t mode = g_shaderMode;
        if (a->Combo("Skin shader", &mode, modes, g_debug ? 3 : 2, nullptr))
        {
            g_shaderMode = mode;
            g_dirty = true;
            Log("card: skin shader mode %d", mode);
        }
        a->ItemTooltip("Live switch. Game shader = NBA's own.\n"
                       "Ours = Burley-profile scattering, two-lobe skin highlight, skin-profile ambient,\n"
                       "replay-quality head/arms on the game camera, wet skin (sweat gloss without\n"
                       "losing pores, slightly deeper colour under the film), better crowd skin.");
        int active = 0;
        for (int i = 0; i < g_replCount; i++)
            active += g_repl[i].created > 0;
        char line[160];
        snprintf(line, sizeof(line), "%d of %d shaders in use", active, g_replCount);
        a->TextDisabled(line);
        if (g_debug)
            for (int i = 0; i < g_replCount; i++)
            {
                const int n = g_repl[i].created;
                snprintf(line, sizeof(line), "%s: %d pipeline%s, %lld binds", g_repl[i].name, n, n == 1 ? "" : "s",
                         (long long) g_repl[i].binds);
                if (n)
                    a->Text(line);
                else
                    a->TextDisabled(line);
            }
        if (g_swapFailed)
            a->TextColored(1.0f, 0.4f, 0.3f, 1.0f, "Some swaps failed, the game shader is used there (see SkinSSS.log)");
    }

    a->Section("Settings");
    if (a->Button("Game look"))
        GameLook();
    a->ItemTooltip("Distance, strength and colour spread = the game's values (scattering stays on)");
    a->SameLine();
    if (a->Button("Plugin defaults"))
        Defaults();
    a->ItemTooltip("Distance 5.7, strength 1.89, albedo mix 1.0, 16 samples, no distance fade, no LODs");
    a->SameLine();
    if (a->Button("Save"))
        g_saveRequest = true;
    a->ItemTooltip("Writes SkinSSS.ini next to SkinSSS.asi (kept for the next launch)");
    if (g_dirty)
        a->TextColored(1.0f, 0.8f, 0.0f, 1.0f, "Unsaved changes");
    else
        a->TextDisabled("Saved in SkinSSS.ini");
}

// --- worker -----------------------------------------------------------------------------------------------------------
DWORD WINAPI Worker(LPVOID)
{
    // shader swap first: the game creates its skin pipelines early (independent of the post-effect build check,
    // it only matches the game's own shader by its container digest)
    {
        wchar_t ini[MAX_PATH];
        IniPath(ini);
        const int mode = (int) GetPrivateProfileIntW(L"SkinSSS", L"ShaderMode", 1, ini);
        g_shaderMode = mode < 0 || mode > (g_debug ? 2 : 1) ? 1 : mode;
        if (GetPrivateProfileIntW(L"SkinSSS", L"ShaderSwap", 1, ini) != 0)
        {
            LoadRepl();
            if (g_replCount > 0)
                g_hooksOk = InstallSwapHooks();
        }
        else
            Log("shader swap: off in ini (ShaderSwap = 0)");
    }

    g_base = (uint64_t) GetModuleHandleW(nullptr);
    bool ok = false;
    for (int tries = 0; tries < 120 && !ok; tries++)   // the records are static data; normally ready at once
    {
        ok = CheckBuild(g_base) && CheckRecords(g_base);
        if (!ok)
            Sleep(500);
    }
    if (!ok)
    {
        g_failed = true;
        Log("build check FAILED: unknown NBA2K27.exe and its scattering variables were not found. Scattering is left alone.");
        return 0;
    }
    Log("build: %s", g_buildId);
    for (int i = 0; i < kCount; i++)
    {
        g_game[i] = Get(g_vars[i]);
        g_start[i] = g_want[i];
    }
    LogValues("build OK, game values");
    g_on = g_enabled;
    Apply(g_on);
    g_ready = true;
    LogValues(g_on ? "forced values ON" : "plugin disabled in ini (F6 / menu card still work)");

    FILETIME iniTime = IniTime();
    ULONGLONG lastToggle = 0, saveAt = 0;
    ULONGLONG ctlNext[kCtlCount] {};
    bool keyDown = false, homeDown = false, endDown = false, dbgDown = false, wasOn = g_on;
    const int iWhite = VarIndex("UseWhiteAlbedo");
    for (int tick = 0;; tick++)
    {
        const ULONGLONG now = GetTickCount64();
        const bool front = GameInFront();
        const bool ctrlHeld = front && (GetAsyncKeyState(VK_CONTROL) & 0x8000) != 0;
        const bool ctrl = ctrlHeld && g_extraKeys;
        auto down = [&](int vk) { return (GetAsyncKeyState(vk) & 0x8000) != 0; };

        // Ctrl + arrows / PageUp / PageDown: step, repeat while held (first repeat after 400 ms, then every 120 ms)
        for (int c = 0; c < kCtlCount; c++)
        {
            if (!ctrl || !down(kCtls[c].vk))
            {
                ctlNext[c] = 0;
                continue;
            }
            if (ctlNext[c] != 0 && now < ctlNext[c])
                continue;
            ctlNext[c] = now + (ctlNext[c] == 0 ? 400 : 120);
            const Ctl& k = kCtls[c];
            const int i = VarIndex(k.var);
            SetWant(k.var, Clamp(Current(i) + k.step, k.lo, k.hi));
            if (k.var2)
                SetWant(k.var2, Clamp(Current(VarIndex(k.var2)) + k.step2, k.lo * 0.5f, k.hi));
            Log("key: %s = %g%s", k.var, g_want[i], k.var2 ? " (+ blue)" : "");
            Beep((DWORD) (300 + 1500 * (g_want[i] - k.lo) / (k.hi - k.lo)), 35);
            saveAt = now + 1000;
        }
        const bool home = ctrl && down(VK_HOME), end = ctrl && down(VK_END), dbg = ctrl && down(g_key);
        if (home && !homeDown)
        {
            for (const char* n : kLook)
                SetWant(n, g_start[VarIndex(n)]);
            g_resetUnset = 1;
            Log("key: look = startup ini values");
            Beep(900, 60), Beep(1200, 60);
            saveAt = now + 1000;
        }
        if (end && !endDown)
        {
            GameLook();
            Log("key: look = game values (scattering stays on)");
            Beep(600, 60), Beep(400, 60);
            saveAt = now + 1000;
        }
        if (dbg && !dbgDown)
        {
            g_want[iWhite] = Current(iWhite) != 0.0f ? 0.0f : 1.0f;
            g_on = true;
            Log("key: debug view %s", g_want[iWhite] != 0.0f ? "ON" : "off");
            Beep(g_want[iWhite] != 0.0f ? 1500 : 500, 60);
        }
        homeDown = home, endDown = end, dbgDown = dbg;

        // F6 alone: on / off
        const bool k = front && !ctrlHeld && down(g_key);
        if (k && !keyDown && now - lastToggle > 300)   // 300 ms: no double toggles from one press
        {
            lastToggle = now;
            g_on = !g_on;
            Log("key: %s", g_on ? "forced values ON" : "game values");
            MessageBeep(g_on ? MB_ICONASTERISK : MB_OK);
        }
        keyDown = k;

        // save: card button, or 1 s after the last hotkey step
        if (g_saveRequest.exchange(false) || (saveAt != 0 && now >= saveAt))
        {
            saveAt = 0;
            SaveIni();
            iniTime = IniTime();   // our own write: no reload
        }
        else if (tick % 10 == 0)   // ini changed on disk -> reload, live (every 0.5 s)
        {
            const FILETIME t = IniTime();
            if (CompareFileTime(&t, &iniTime) != 0)
            {
                iniTime = t;
                LoadIni();
                g_on = g_enabled;
                g_resetUnset = 1;
                LogValues("ini reloaded");
            }
        }

        // apply: variables back to "game" get the game's value once; then everything wanted (or the game's when off)
        if (g_resetUnset.exchange(0))
            for (int i = 0; i < kCount; i++)
                if (std::isnan(g_want[i]))
                    Set(g_vars[i], g_game[i]);
        const bool on = g_on;
        if (on || wasOn)
            Apply(on);   // cheap: writes only values that changed
        wasOn = on;
        if (g_debug && tick % 200 == 0 && tick > 0)   // every 10 s: are our pipelines bound?
            for (int i = 0; i < g_replCount; i++)
                if (g_repl[i].created)
                    Log("shader swap: %s binds %lld (mode %d)", g_repl[i].name, (long long) g_repl[i].binds,
                        (int) g_shaderMode);
        Sleep(50);
    }
}
}   // namespace

// OptiScaler plugin API: the "Skin SSS" card on the Plugins page. Older OptiScaler builds don't call this; the
// plugin then works with the ini and the hotkeys only.
extern "C" __declspec(dllexport) bool OptiPluginInit(const OptiPluginApi* api, OptiPlugin* plugin)
{
    if (api == nullptr || api->RegisterTab == nullptr || api->SliderFloat == nullptr)
        return false;
    g_api = api;
    g_self = plugin;
    const bool ok = api->RegisterTab(plugin, "Skin SSS",
                                     "NBA 2K27 skin: scattering on and tuned, our skin shading", DrawCard,
                                     nullptr);
    Log("OptiScaler plugin API v%u: menu card %s", api->version, ok ? "registered" : "NOT registered");
    if (api->Log)
        api->Log(plugin, OptiLog_Info, ok ? "Skin SSS card registered" : "Skin SSS card not registered");
    return ok;
}

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID)
{
    if (reason != DLL_PROCESS_ATTACH)
        return TRUE;
    DisableThreadLibraryCalls(module);
    InitializeCriticalSection(&g_logLock);
    GetModuleFileNameW(module, g_dir, MAX_PATH);
    if (wchar_t* s = wcsrchr(g_dir, L'\\'))
        s[1] = 0;
    wchar_t logPath[MAX_PATH];
    swprintf(logPath, MAX_PATH, L"%sSkinSSS.log", g_dir);
    g_log = _wfopen(logPath, L"w");
    LoadIni();
    Log("SkinSSS start, enabled=%d togglekey=0x%x", g_enabled ? 1 : 0, g_key);
    if (HANDLE t = CreateThread(nullptr, 0, Worker, nullptr, 0, nullptr))
        CloseHandle(t);
    return TRUE;
}
