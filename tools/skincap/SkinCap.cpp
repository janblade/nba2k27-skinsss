// SkinCap.asi - NBA 2K27 skin / subsurface pass capture (task nba2k27-skin-sss, step S2).
//
// Loaded by OptiScaler from OptiScaler\plugins (LoadAsiPlugins = true). Read-only with respect to the
// game: every hooked call is forwarded unchanged, nothing is inserted or skipped, foreign memory is
// only read inside __try/__except.
//
// What it records:
//   P lines   every pipeline as it is created (graphics, compute, stream, pipeline library), named by
//             the DXBC container hash (bytes 4..19) looked up in skincap.known (the static pso_full set:
//             "<32 hex> <16 hex name> <PS|VS> <tag>"). Graphics lines carry RT/DSV formats and the
//             stencil state, so skin draws (stencil REPLACE) are visible.
//   shaders\  the bytecode of every shader whose hash is NOT in skincap.known (all compute shaders, so
//             the EFFECT_SUBSURFACE pass, plus any graphics shader missing from the archives).
//   windows   while a capture window is open (trigger file "<out>\trigger", or auto timers), per command
//             list the ordered runs: R = one bound pipeline and what was issued with it (draws, index
//             count, dispatches + last group count, ExecuteIndirect, stencil ref), M = PIX markers,
//             L = list reset/close, E = submissions. Pass order of skin draws -> SSS compute falls out.
//
// Config: SkinCap.ini next to the .asi (or the file named by SKINCAP_INI), key=value lines:
//   out=H:\Temp\skin-sss\cap         output dir (log, shaders\, trigger)
//   known=H:\Temp\skin-sss\cap\skincap.known
//   window_ms=400                    capture window length
//   auto_first_s=0  auto_every_s=0   automatic windows (0 = off)
//   window_on_start=0                open one window as soon as hooks are in (self-test)
//   max_window_lines=400000

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <d3d12.h>
#include <dxgi1_6.h>
#include <intrin.h>

#include "detours.h"

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#pragma comment(lib, "d3d12.lib")
#pragma comment(lib, "dxgi.lib")

namespace
{

// ---------------------------------------------------------------- config
wchar_t g_dir[MAX_PATH], g_out[MAX_PATH], g_known[MAX_PATH], g_logPath[MAX_PATH], g_shaderDir[MAX_PATH], g_trigger[MAX_PATH];
int g_windowMs = 400, g_autoFirst = 0, g_autoEvery = 0, g_windowOnStart = 0;
long g_maxWindowLines = 400000;

void Trim(char* s)
{
    size_t n = strlen(s);
    while (n && (s[n - 1] == '\r' || s[n - 1] == '\n' || s[n - 1] == ' ' || s[n - 1] == '\t'))
        s[--n] = 0;
}

void LoadConfig()
{
    swprintf_s(g_out, L"%s", g_dir);
    wchar_t ini[MAX_PATH];
    if (!GetEnvironmentVariableW(L"SKINCAP_INI", ini, MAX_PATH))
        swprintf_s(ini, L"%s\\SkinCap.ini", g_dir);
    FILE* f = nullptr;
    if (!_wfopen_s(&f, ini, L"rb") && f)
    {
        char line[600];
        while (fgets(line, sizeof(line), f))
        {
            Trim(line);
            char* eq = strchr(line, '=');
            if (!eq || line[0] == ';' || line[0] == '#')
                continue;
            *eq = 0;
            char* k = line;
            char* v = eq + 1;
            Trim(k);
            while (*v == ' ')
                ++v;
            if (!strcmp(k, "out"))
                swprintf_s(g_out, L"%S", v);
            else if (!strcmp(k, "known"))
                swprintf_s(g_known, L"%S", v);
            else if (!strcmp(k, "window_ms"))
                g_windowMs = atoi(v);
            else if (!strcmp(k, "auto_first_s"))
                g_autoFirst = atoi(v);
            else if (!strcmp(k, "auto_every_s"))
                g_autoEvery = atoi(v);
            else if (!strcmp(k, "window_on_start"))
                g_windowOnStart = atoi(v);
            else if (!strcmp(k, "max_window_lines"))
                g_maxWindowLines = atol(v);
        }
        fclose(f);
    }
    if (!g_known[0])
        swprintf_s(g_known, L"%s\\skincap.known", g_out);
    CreateDirectoryW(g_out, nullptr);
    swprintf_s(g_logPath, L"%s\\SkinCap.log", g_out);
    swprintf_s(g_shaderDir, L"%s\\shaders", g_out);
    swprintf_s(g_trigger, L"%s\\trigger", g_out);
    CreateDirectoryW(g_shaderDir, nullptr);
}

// ---------------------------------------------------------------- log (double buffered, flushed by the worker)
constexpr size_t kLogBytes = 32ull << 20;
char* g_buf[2] = {};
int g_cur = 0;
size_t g_used = 0;
volatile LONG g_dropped = 0;
CRITICAL_SECTION g_logLock, g_flushLock;
LARGE_INTEGER g_freq {}, g_t0 {};

void Log(const char* fmt, ...)
{
    char line[1024];
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    int n = sprintf_s(line, "%10.3f ", 1000.0 * double(now.QuadPart - g_t0.QuadPart) / double(g_freq.QuadPart));
    va_list a;
    va_start(a, fmt);
    const int m = vsnprintf(line + n, sizeof(line) - n - 2, fmt, a);
    va_end(a);
    n = m < 0 ? int(sizeof(line)) - 2 : (n + m > int(sizeof(line)) - 2 ? int(sizeof(line)) - 2 : n + m);
    line[n++] = '\n';
    EnterCriticalSection(&g_logLock);
    if (g_buf[g_cur] && g_used + n <= kLogBytes)
    {
        memcpy(g_buf[g_cur] + g_used, line, n);
        g_used += n;
    }
    else
        InterlockedIncrement(&g_dropped);
    LeaveCriticalSection(&g_logLock);
}

void Flush()
{
    EnterCriticalSection(&g_flushLock);
    EnterCriticalSection(&g_logLock);
    char* b = g_buf[g_cur];
    const size_t n = g_used;
    g_cur ^= 1;
    g_used = 0;
    LeaveCriticalSection(&g_logLock);
    if (n)
    {
        FILE* f = nullptr;
        if (!_wfopen_s(&f, g_logPath, L"ab") && f)
        {
            fwrite(b, 1, n, f);
            fclose(f);
        }
    }
    LeaveCriticalSection(&g_flushLock);
}

// ---------------------------------------------------------------- known static shaders
struct Known
{
    uint8_t h[16];
    char name[17];
    char kind[3];
    char tag[12];
};
Known* g_kn = nullptr;
int g_nKn = 0;

int HexNib(char c)
{
    return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}

int CmpKnown(const void* a, const void* b)
{
    return memcmp(static_cast<const Known*>(a)->h, static_cast<const Known*>(b)->h, 16);
}

void LoadKnown()
{
    FILE* f = nullptr;
    if (_wfopen_s(&f, g_known, L"rb") || !f)
        return;
    int cap = 1 << 16;
    g_kn = static_cast<Known*>(malloc(sizeof(Known) * cap));
    char line[256];
    while (g_kn && fgets(line, sizeof(line), f))
    {
        Trim(line);
        Known k {};
        bool ok = strlen(line) > 33 && line[32] == ' ';
        for (int i = 0; ok && i < 16; ++i)
        {
            const int hi = HexNib(line[2 * i]), lo = HexNib(line[2 * i + 1]);
            ok = hi >= 0 && lo >= 0;
            k.h[i] = uint8_t(hi << 4 | lo);
        }
        if (!ok || sscanf_s(line + 33, "%16s %2s %11s", k.name, unsigned(sizeof(k.name)), k.kind, unsigned(sizeof(k.kind)), k.tag,
                            unsigned(sizeof(k.tag))) < 2)
            continue;
        if (!k.tag[0])
            strcpy_s(k.tag, "-");
        if (g_nKn == cap)
        {
            cap *= 2;
            Known* n = static_cast<Known*>(realloc(g_kn, sizeof(Known) * cap));
            if (!n)
                break;
            g_kn = n;
        }
        g_kn[g_nKn++] = k;
    }
    fclose(f);
    if (g_kn)
        qsort(g_kn, g_nKn, sizeof(Known), CmpKnown);
}

const Known* FindKnown(const uint8_t* h)
{
    int lo = 0, hi = g_nKn - 1;
    while (lo <= hi)
    {
        const int mid = (lo + hi) / 2;
        const int c = memcmp(g_kn[mid].h, h, 16);
        if (!c)
            return &g_kn[mid];
        if (c < 0)
            lo = mid + 1;
        else
            hi = mid - 1;
    }
    return nullptr;
}

// ---------------------------------------------------------------- pipeline table (open addressing, key = PSO pointer)
struct PsoRec
{
    void* volatile pso;
    const Known* kn;   // main shader (PS, else VS; CS) if static
    uint8_t h[16];     // main shader DXBC hash
    char kind;         // 'G' graphics, 'C' compute
    uint8_t nrt, stEn, stRead, stWrite, stPass, depthFunc, depthWrite;
    uint32_t rt0, dsv;
};
constexpr int kPsoBits = 19;
constexpr size_t kPsoSlots = size_t(1) << kPsoBits;
PsoRec* g_pso = nullptr;
CRITICAL_SECTION g_psoLock;
volatile LONG g_nPso = 0, g_nGfx = 0, g_nCs = 0, g_nSkin = 0, g_psoFull = 0;

size_t Slot(const void* p, int bits)
{
    return size_t((uint64_t(reinterpret_cast<uintptr_t>(p)) >> 4) * 0x9E3779B97F4A7C15ull >> (64 - bits));
}

PsoRec* PsoFind(const void* pso)
{
    if (!pso || !g_pso)
        return nullptr;
    size_t i = Slot(pso, kPsoBits);
    for (int probe = 0; probe < 128; ++probe, i = (i + 1) & (kPsoSlots - 1))
    {
        void* k = g_pso[i].pso;
        if (k == pso)
            return &g_pso[i];
        if (!k)
            return nullptr;
    }
    return nullptr;
}

void PsoInsert(const PsoRec& r)
{
    if (!g_pso)
        return;
    EnterCriticalSection(&g_psoLock);
    size_t i = Slot(r.pso, kPsoBits);
    for (int probe = 0; probe < 128; ++probe, i = (i + 1) & (kPsoSlots - 1))
    {
        if (g_pso[i].pso == r.pso || !g_pso[i].pso)
        {
            const bool fresh = !g_pso[i].pso;
            PsoRec& d = g_pso[i];
            d.kn = r.kn;
            memcpy(d.h, r.h, 16);
            d.kind = r.kind;
            d.nrt = r.nrt;
            d.stEn = r.stEn;
            d.stRead = r.stRead;
            d.stWrite = r.stWrite;
            d.stPass = r.stPass;
            d.depthFunc = r.depthFunc;
            d.depthWrite = r.depthWrite;
            d.rt0 = r.rt0;
            d.dsv = r.dsv;
            MemoryBarrier();
            d.pso = r.pso;
            if (fresh)
                InterlockedIncrement(&g_nPso);
            LeaveCriticalSection(&g_psoLock);
            return;
        }
    }
    InterlockedIncrement(&g_psoFull);
    LeaveCriticalSection(&g_psoLock);
}

// set of dumped hashes (first 8 bytes), so each unknown shader is written once
constexpr int kDumpBits = 17;
uint64_t* g_dumped = nullptr;
CRITICAL_SECTION g_dumpLock;
volatile LONG g_nDumped = 0;

bool MarkDumped(uint64_t k)
{
    if (!k)
        k = 1;
    EnterCriticalSection(&g_dumpLock);
    size_t i = size_t(k * 0x9E3779B97F4A7C15ull >> (64 - kDumpBits));
    for (int probe = 0; probe < 4096; ++probe, i = (i + 1) & ((size_t(1) << kDumpBits) - 1))
    {
        if (g_dumped[i] == k)
        {
            LeaveCriticalSection(&g_dumpLock);
            return false;
        }
        if (!g_dumped[i])
        {
            g_dumped[i] = k;
            LeaveCriticalSection(&g_dumpLock);
            return true;
        }
    }
    LeaveCriticalSection(&g_dumpLock);
    return false;
}

void Hex(const uint8_t* h, int n, char* out)
{
    for (int i = 0; i < n; ++i)
        sprintf_s(out + 2 * i, 3, "%02x", h[i]);
}

// Reads the container hash; for an unknown shader writes its bytecode once. Returns false if the
// bytecode is not a DXBC container.
bool NoteShader(const void* bc, size_t len, const char* stage, uint8_t* hashOut, const Known** knOut)
{
    *knOut = nullptr;
    if (!bc || len < 32)
        return false;
    __try
    {
        const uint8_t* p = static_cast<const uint8_t*>(bc);
        if (p[0] != 'D' || p[1] != 'X' || p[2] != 'B' || p[3] != 'C')
            return false;
        memcpy(hashOut, p + 4, 16);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        return false;
    }
    *knOut = FindKnown(hashOut);
    if (*knOut)
        return true;
    uint64_t k;
    memcpy(&k, hashOut, 8);
    if (!MarkDumped(k))
        return true;
    char hex[33];
    Hex(hashOut, 16, hex);
    wchar_t path[MAX_PATH];
    swprintf_s(path, L"%s\\%S.%S.dxbc", g_shaderDir, hex, stage);
    // Copy first: the caller's bytecode pointer is only valid for this call, and a fault must not
    // leave a half-written file behind.
    void* copy = malloc(len);
    bool ok = copy != nullptr;
    __try
    {
        if (ok)
            memcpy(copy, bc, len);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        ok = false;
    }
    if (ok)
    {
        FILE* f = nullptr;
        if (!_wfopen_s(&f, path, L"wb") && f)
        {
            fwrite(copy, 1, len, f);
            fclose(f);
            InterlockedIncrement(&g_nDumped);
        }
    }
    free(copy);
    return true;
}

const char* Id(const PsoRec* r, char* buf)
{
    if (!r)
        return "?";
    if (r->kn)
        return r->kn->name;
    buf[0] = 'x';
    Hex(r->h, 8, buf + 1);
    return buf;
}

const char* Tag(const PsoRec* r)
{
    return r && r->kn ? r->kn->tag : "-";
}

struct Gfx
{
    const void* vs = nullptr;
    size_t vsLen = 0;
    const void* ps = nullptr;
    size_t psLen = 0;
    const void* cs = nullptr;
    size_t csLen = 0;
    bool other = false;   // HS/DS/GS/AS/MS present
    uint8_t nrt = 0, stEn = 0, stRead = 0, stWrite = 0, stPass = 0, depthFunc = 0, depthWrite = 0;
    uint32_t rt0 = 0, dsv = 0;
};

void NotePipeline(void* pso, const Gfx& g, const char* via)
{
    PsoRec r {};
    r.pso = pso;
    char vsHex[18] = "-";
    if (g.cs)
    {
        r.kind = 'C';
        if (!NoteShader(g.cs, g.csLen, "cs", r.h, &r.kn))
            return;
        InterlockedIncrement(&g_nCs);
    }
    else
    {
        r.kind = 'G';
        uint8_t vh[16] = {};
        const Known* vk = nullptr;
        const bool haveVs = NoteShader(g.vs, g.vsLen, "vs", vh, &vk);
        if (haveVs)
        {
            if (vk)
                strcpy_s(vsHex, vk->name);
            else
            {
                vsHex[0] = 'x';
                Hex(vh, 8, vsHex + 1);
            }
        }
        if (g.ps)
        {
            if (!NoteShader(g.ps, g.psLen, "ps", r.h, &r.kn))
                return;
        }
        else if (haveVs)
        {
            memcpy(r.h, vh, 16);
            r.kn = vk;
        }
        r.nrt = g.nrt;
        r.rt0 = g.rt0;
        r.dsv = g.dsv;
        r.stEn = g.stEn;
        r.stRead = g.stRead;
        r.stWrite = g.stWrite;
        r.stPass = g.stPass;
        r.depthFunc = g.depthFunc;
        r.depthWrite = g.depthWrite;
        InterlockedIncrement(&g_nGfx);
        if (r.kn && !strcmp(r.kn->tag, "skin"))
            InterlockedIncrement(&g_nSkin);
    }
    PsoInsert(r);
    char id[20];
    if (r.kind == 'C')
        Log("P C pso=%p %s %s via %s", pso, Id(&r, id), Tag(&r), via);
    else
        Log("P G pso=%p %s %s %s vs=%s rt=%u f=%u dsv=%u z=%u/%u st=%u r%02x w%02x p%u%s via %s", pso, g.ps ? "ps" : "vs-only",
            Id(&r, id), Tag(&r), vsHex, r.nrt, r.rt0, r.dsv, r.depthFunc, r.depthWrite, r.stEn, r.stRead, r.stWrite, r.stPass,
            g.other ? " +stages" : "", via);
}

void FromDesc(const D3D12_GRAPHICS_PIPELINE_STATE_DESC* d, Gfx& g)
{
    g.vs = d->VS.pShaderBytecode;
    g.vsLen = d->VS.BytecodeLength;
    g.ps = d->PS.pShaderBytecode;
    g.psLen = d->PS.BytecodeLength;
    g.other = d->HS.pShaderBytecode || d->DS.pShaderBytecode || d->GS.pShaderBytecode;
    g.nrt = uint8_t(d->NumRenderTargets);
    g.rt0 = d->NumRenderTargets ? uint32_t(d->RTVFormats[0]) : 0;
    g.dsv = uint32_t(d->DSVFormat);
    g.depthFunc = d->DepthStencilState.DepthEnable ? uint8_t(d->DepthStencilState.DepthFunc) : 0;
    g.depthWrite = uint8_t(d->DepthStencilState.DepthWriteMask);
    g.stEn = uint8_t(d->DepthStencilState.StencilEnable);
    g.stRead = d->DepthStencilState.StencilReadMask;
    g.stWrite = d->DepthStencilState.StencilWriteMask;
    g.stPass = uint8_t(d->DepthStencilState.FrontFace.StencilPassOp);
}

// Pipeline-state stream: each subobject is pointer-aligned as a whole; its payload follows the 4-byte
// type at the payload's own alignment. Sizes are those of CD3DX12_PIPELINE_STATE_STREAM_* in d3dx12.h.
bool FromStream(const D3D12_PIPELINE_STATE_STREAM_DESC* sd, Gfx& g)
{
    const uint8_t* p = static_cast<const uint8_t*>(sd->pPipelineStateSubobjectStream);
    const uint8_t* end = p + sd->SizeInBytes;
    bool depthSet = false;
    while (p + 8 <= end)
    {
        const uint32_t type = *reinterpret_cast<const uint32_t*>(p);
        size_t step = 0;
        switch (type)
        {
        case 0: step = 16; break;                                            // root signature
        case 1: case 2: case 3: case 4: case 5: case 6: case 24: case 25:    // VS PS DS HS GS CS AS MS
        {
            const auto* bc = reinterpret_cast<const D3D12_SHADER_BYTECODE*>(p + 8);
            if (type == 1) { g.vs = bc->pShaderBytecode; g.vsLen = bc->BytecodeLength; }
            else if (type == 2) { g.ps = bc->pShaderBytecode; g.psLen = bc->BytecodeLength; }
            else if (type == 6) { g.cs = bc->pShaderBytecode; g.csLen = bc->BytecodeLength; }
            else if (bc->pShaderBytecode) g.other = true;
            step = 24;
            break;
        }
        case 7: step = 40; break;                                            // stream output
        case 8: step = 336; break;                                           // blend
        case 9: case 13: case 14: case 18: case 20: step = 8; break;         // sample mask, strip cut, topology, node mask, flags
        case 10: case 27: case 28: step = 48; break;                         // rasterizer, 1, 2
        case 11: case 21:                                                    // depth stencil, 1
        {
            const uint8_t* q = p + 4;
            g.depthFunc = *reinterpret_cast<const uint32_t*>(q) ? uint8_t(*reinterpret_cast<const uint32_t*>(q + 8)) : 0;
            g.depthWrite = uint8_t(*reinterpret_cast<const uint32_t*>(q + 4));
            g.stEn = uint8_t(*reinterpret_cast<const uint32_t*>(q + 12));
            g.stRead = q[16];
            g.stWrite = q[17];
            g.stPass = uint8_t(*reinterpret_cast<const uint32_t*>(q + 28));
            depthSet = true;
            step = type == 11 ? 56 : 64;
            break;
        }
        case 26:                                                             // depth stencil 2
        {
            const uint8_t* q = p + 4;
            g.depthFunc = *reinterpret_cast<const uint32_t*>(q) ? uint8_t(*reinterpret_cast<const uint32_t*>(q + 8)) : 0;
            g.depthWrite = uint8_t(*reinterpret_cast<const uint32_t*>(q + 4));
            g.stEn = uint8_t(*reinterpret_cast<const uint32_t*>(q + 12));
            g.stPass = uint8_t(*reinterpret_cast<const uint32_t*>(q + 24));
            g.stRead = q[32];
            g.stWrite = q[33];
            depthSet = true;
            step = 64;
            break;
        }
        case 12: case 19: step = 24; break;                                  // input layout, cached PSO
        case 15:                                                             // RT formats
        {
            const auto* f = reinterpret_cast<const D3D12_RT_FORMAT_ARRAY*>(p + 4);
            g.nrt = uint8_t(f->NumRenderTargets);
            g.rt0 = f->NumRenderTargets ? uint32_t(f->RTFormats[0]) : 0;
            step = 40;
            break;
        }
        case 16: g.dsv = *reinterpret_cast<const uint32_t*>(p + 4); step = 8; break;
        case 17: step = 16; break;                                           // sample desc
        case 22: step = 32; break;                                           // view instancing
        default: return false;                                               // unknown kind: stop, keep what we have
        }
        p += step;
    }
    if (!depthSet && !g.cs)
        g.depthFunc = uint8_t(D3D12_COMPARISON_FUNC_LESS);   // stream default: depth on, LESS
    return true;
}

// ---------------------------------------------------------------- capture window and per-list state
volatile LONG g_win = 0;
volatile LONG g_winLines = 0;
volatile LONG g_winNo = 0;

inline bool InWin()
{
    return g_win != 0;
}

bool WinBudget()
{
    return InterlockedIncrement(&g_winLines) <= g_maxWindowLines;
}

struct ListSt
{
    void* volatile list;
    const PsoRec* rec;
    void* pso;
    uint32_t draws, disp, ei, stencilRef, gx, gy, gz;
    uint64_t prims;
    LONG win;   // window number this state belongs to
};
constexpr int kListBits = 14;
ListSt* g_ls = nullptr;

ListSt* ListOf(void* list)
{
    size_t i = Slot(list, kListBits);
    for (int probe = 0; probe < 256; ++probe, i = (i + 1) & ((size_t(1) << kListBits) - 1))
    {
        void* k = g_ls[i].list;
        if (k == list)
            break;
        if (!k && InterlockedCompareExchangePointer(&g_ls[i].list, list, nullptr) == nullptr)
            break;
        if (g_ls[i].list == list)
            break;
        if (probe == 255)
            return nullptr;
    }
    ListSt* s = &g_ls[i];
    if (s->win != g_winNo)
    {
        s->win = g_winNo;
        s->rec = nullptr;
        s->pso = nullptr;
        s->draws = s->disp = s->ei = s->stencilRef = s->gx = s->gy = s->gz = 0;
        s->prims = 0;
    }
    return s;
}

void EmitRun(void* list, ListSt* s)
{
    if (!(s->draws | s->disp | s->ei))
        return;
    if (WinBudget())
    {
        char id[20];
        const PsoRec* r = s->rec;
        Log("R %p %c %s %s d=%u n=%llu x=%u g=%u,%u,%u ei=%u sr=%u%s", list, r ? r->kind : '?', s->pso ? Id(r, id) : "none",
            Tag(r), s->draws, static_cast<unsigned long long>(s->prims), s->disp, s->gx, s->gy, s->gz, s->ei, s->stencilRef,
            s->pso && !r ? " (pso not seen)" : "");
    }
    s->draws = s->disp = s->ei = 0;
    s->prims = 0;
}

// ---------------------------------------------------------------- hooks: command list (implementation detours)
using CloseFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*);
using ResetFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, ID3D12CommandAllocator*, ID3D12PipelineState*);
using DrawFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, UINT, UINT, UINT, UINT);
using DrawIdxFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, UINT, UINT, UINT, INT, UINT);
using DispatchFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, UINT, UINT, UINT);
using StencilRefFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, UINT);
using SetPsoFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, ID3D12PipelineState*);
using EventFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, UINT, const void*, UINT);
using EndEventFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*);
using ExecIndFn = void(STDMETHODCALLTYPE*)(ID3D12GraphicsCommandList*, ID3D12CommandSignature*, UINT, ID3D12Resource*, UINT64,
                                           ID3D12Resource*, UINT64);
using ExecFn = void(STDMETHODCALLTYPE*)(ID3D12CommandQueue*, UINT, ID3D12CommandList* const*);

CloseFn o_close;
ResetFn o_reset;
DrawFn o_draw;
DrawIdxFn o_drawIdx;
DispatchFn o_dispatch;
StencilRefFn o_stencilRef;
SetPsoFn o_setPso;
EventFn o_setMarker, o_beginEvent;
EndEventFn o_endEvent;
ExecIndFn o_execInd;
ExecFn o_exec;

HRESULT STDMETHODCALLTYPE H_Close(ID3D12GraphicsCommandList* l)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            EmitRun(l, s);
            if (WinBudget())
                Log("L %p close", static_cast<void*>(l));
        }
    return o_close(l);
}

HRESULT STDMETHODCALLTYPE H_Reset(ID3D12GraphicsCommandList* l, ID3D12CommandAllocator* a, ID3D12PipelineState* p)
{
    const HRESULT hr = o_reset(l, a, p);
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            s->draws = s->disp = s->ei = 0;
            s->prims = 0;
            s->pso = p;
            s->rec = PsoFind(p);
            if (WinBudget())
                Log("L %p reset type=%d", static_cast<void*>(l), int(l->GetType()));
        }
    return hr;
}

void STDMETHODCALLTYPE H_SetPso(ID3D12GraphicsCommandList* l, ID3D12PipelineState* p)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            EmitRun(l, s);
            s->pso = p;
            s->rec = PsoFind(p);
        }
    o_setPso(l, p);
}

void STDMETHODCALLTYPE H_Draw(ID3D12GraphicsCommandList* l, UINT vc, UINT ic, UINT sv, UINT si)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            ++s->draws;
            s->prims += uint64_t(vc) * ic;
        }
    o_draw(l, vc, ic, sv, si);
}

void STDMETHODCALLTYPE H_DrawIdx(ID3D12GraphicsCommandList* l, UINT ic, UINT inst, UINT si, INT bv, UINT sinst)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            ++s->draws;
            s->prims += uint64_t(ic) * inst;
        }
    o_drawIdx(l, ic, inst, si, bv, sinst);
}

void STDMETHODCALLTYPE H_Dispatch(ID3D12GraphicsCommandList* l, UINT x, UINT y, UINT z)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            ++s->disp;
            s->gx = x;
            s->gy = y;
            s->gz = z;
        }
    o_dispatch(l, x, y, z);
}

void STDMETHODCALLTYPE H_ExecInd(ID3D12GraphicsCommandList* l, ID3D12CommandSignature* sig, UINT mx, ID3D12Resource* ab, UINT64 ao,
                                 ID3D12Resource* cb, UINT64 co)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
            ++s->ei;
    o_execInd(l, sig, mx, ab, ao, cb, co);
}

void STDMETHODCALLTYPE H_StencilRef(ID3D12GraphicsCommandList* l, UINT ref)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            if (s->stencilRef != ref)
                EmitRun(l, s);
            s->stencilRef = ref;
        }
    o_stencilRef(l, ref);
}

// PIX markers: metadata 0 = UTF-16, 1 = ANSI, 2 = PIX-encoded (string bytes packed in 8-byte words
// after a header) - printable bytes are kept in every case.
void Marker(ID3D12GraphicsCommandList* l, const char* what, UINT meta, const void* data, UINT size)
{
    ListSt* s = ListOf(l);
    if (!s)
        return;
    EmitRun(l, s);
    if (!WinBudget())
        return;
    char text[160];
    int n = 0;
    __try
    {
        const uint8_t* b = static_cast<const uint8_t*>(data);
        if (meta == 0)
            for (UINT i = 0; i + 1 < size && n < 150; i += 2)
            {
                const wchar_t c = *reinterpret_cast<const wchar_t*>(b + i);
                if (!c)
                    break;
                text[n++] = c >= 32 && c < 127 ? char(c) : '.';
            }
        else
            for (UINT i = meta == 2 ? 16 : 0; i < size && n < 150; ++i)
                if (b[i] >= 32 && b[i] < 127)
                    text[n++] = char(b[i]);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
    }
    text[n] = 0;
    Log("M %p %s m%u '%s'", static_cast<void*>(l), what, meta, text);
}

void STDMETHODCALLTYPE H_SetMarker(ID3D12GraphicsCommandList* l, UINT m, const void* d, UINT sz)
{
    if (InWin())
        Marker(l, "mark", m, d, sz);
    o_setMarker(l, m, d, sz);
}

void STDMETHODCALLTYPE H_BeginEvent(ID3D12GraphicsCommandList* l, UINT m, const void* d, UINT sz)
{
    if (InWin())
        Marker(l, "begin", m, d, sz);
    o_beginEvent(l, m, d, sz);
}

void STDMETHODCALLTYPE H_EndEvent(ID3D12GraphicsCommandList* l)
{
    if (InWin())
        if (ListSt* s = ListOf(l))
        {
            EmitRun(l, s);
            if (WinBudget())
                Log("M %p end", static_cast<void*>(l));
        }
    o_endEvent(l);
}

void STDMETHODCALLTYPE H_Exec(ID3D12CommandQueue* q, UINT n, ID3D12CommandList* const* lists)
{
    if (InWin() && WinBudget())
    {
        char line[700];
        int u = sprintf_s(line, "E %p n=%u:", static_cast<void*>(q), n);
        for (UINT i = 0; i < n && u < 680; ++i)
            u += sprintf_s(line + u, sizeof(line) - u, " %p", static_cast<void*>(lists[i]));
        Log("%s", line);
    }
    o_exec(q, n, lists);
}

// ---------------------------------------------------------------- hooks: device / pipeline library
using CreateGpsoFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device*, const D3D12_GRAPHICS_PIPELINE_STATE_DESC*, REFIID, void**);
using CreateCpsoFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device*, const D3D12_COMPUTE_PIPELINE_STATE_DESC*, REFIID, void**);
using CreatePsoFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device2*, const D3D12_PIPELINE_STATE_STREAM_DESC*, REFIID, void**);
using CreateLibFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device1*, const void*, SIZE_T, REFIID, void**);
using LoadGFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12PipelineLibrary*, LPCWSTR, const D3D12_GRAPHICS_PIPELINE_STATE_DESC*, REFIID, void**);
using LoadCFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12PipelineLibrary*, LPCWSTR, const D3D12_COMPUTE_PIPELINE_STATE_DESC*, REFIID, void**);
using LoadPFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12PipelineLibrary1*, LPCWSTR, const D3D12_PIPELINE_STATE_STREAM_DESC*, REFIID, void**);

CreateGpsoFn o_createGpso;
CreateCpsoFn o_createCpso;
CreatePsoFn o_createPso;
CreateLibFn o_createLib;
LoadGFn o_loadG;
LoadCFn o_loadC;
LoadPFn o_loadP;
volatile LONG g_libs = 0, g_libLoads = 0, g_streamUnparsed = 0;

void GfxFromDesc(void* pso, const D3D12_GRAPHICS_PIPELINE_STATE_DESC* d, const char* via)
{
    Gfx g;
    __try
    {
        FromDesc(d, g);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        return;
    }
    NotePipeline(pso, g, via);
}

void CsFromDesc(void* pso, const D3D12_COMPUTE_PIPELINE_STATE_DESC* d, const char* via)
{
    Gfx g;
    __try
    {
        g.cs = d->CS.pShaderBytecode;
        g.csLen = d->CS.BytecodeLength;
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        return;
    }
    NotePipeline(pso, g, via);
}

void StreamFromDesc(void* pso, const D3D12_PIPELINE_STATE_STREAM_DESC* d, const char* via)
{
    Gfx g;
    bool ok = false;
    __try
    {
        ok = FromStream(d, g);
    }
    __except (EXCEPTION_EXECUTE_HANDLER)
    {
        ok = false;
    }
    if (!ok && InterlockedIncrement(&g_streamUnparsed) <= 16)
        Log("  stream PSO %p: unknown subobject, partial parse", pso);
    if (g.cs || g.vs || g.ps)
        NotePipeline(pso, g, via);
}

HRESULT STDMETHODCALLTYPE H_CreateGpso(ID3D12Device* dv, const D3D12_GRAPHICS_PIPELINE_STATE_DESC* d, REFIID riid, void** out)
{
    const HRESULT hr = o_createGpso(dv, d, riid, out);
    if (SUCCEEDED(hr) && d && out && *out)
        GfxFromDesc(*out, d, "CreateGraphicsPipelineState");
    return hr;
}

HRESULT STDMETHODCALLTYPE H_CreateCpso(ID3D12Device* dv, const D3D12_COMPUTE_PIPELINE_STATE_DESC* d, REFIID riid, void** out)
{
    const HRESULT hr = o_createCpso(dv, d, riid, out);
    if (SUCCEEDED(hr) && d && out && *out)
        CsFromDesc(*out, d, "CreateComputePipelineState");
    return hr;
}

HRESULT STDMETHODCALLTYPE H_CreatePso(ID3D12Device2* dv, const D3D12_PIPELINE_STATE_STREAM_DESC* d, REFIID riid, void** out)
{
    const HRESULT hr = o_createPso(dv, d, riid, out);
    if (SUCCEEDED(hr) && d && out && *out)
        StreamFromDesc(*out, d, "CreatePipelineState");
    return hr;
}

HRESULT STDMETHODCALLTYPE H_LoadG(ID3D12PipelineLibrary* lib, LPCWSTR name, const D3D12_GRAPHICS_PIPELINE_STATE_DESC* d, REFIID riid,
                                  void** out)
{
    const HRESULT hr = o_loadG(lib, name, d, riid, out);
    InterlockedIncrement(&g_libLoads);
    if (SUCCEEDED(hr) && d && out && *out)
        GfxFromDesc(*out, d, "Library::LoadGraphicsPipeline");
    return hr;
}

HRESULT STDMETHODCALLTYPE H_LoadC(ID3D12PipelineLibrary* lib, LPCWSTR name, const D3D12_COMPUTE_PIPELINE_STATE_DESC* d, REFIID riid,
                                  void** out)
{
    const HRESULT hr = o_loadC(lib, name, d, riid, out);
    InterlockedIncrement(&g_libLoads);
    if (SUCCEEDED(hr) && d && out && *out)
        CsFromDesc(*out, d, "Library::LoadComputePipeline");
    return hr;
}

HRESULT STDMETHODCALLTYPE H_LoadP(ID3D12PipelineLibrary1* lib, LPCWSTR name, const D3D12_PIPELINE_STATE_STREAM_DESC* d, REFIID riid,
                                  void** out)
{
    const HRESULT hr = o_loadP(lib, name, d, riid, out);
    InterlockedIncrement(&g_libLoads);
    if (SUCCEEDED(hr) && d && out && *out)
        StreamFromDesc(*out, d, "Library1::LoadPipeline");
    return hr;
}

bool Detour(void* impl, void* hook, void** orig, const char* what);
void HookLibrary(void* lib);

HRESULT STDMETHODCALLTYPE H_CreateLib(ID3D12Device1* dv, const void* blob, SIZE_T len, REFIID riid, void** out)
{
    const HRESULT hr = o_createLib(dv, blob, len, riid, out);
    const LONG n = InterlockedIncrement(&g_libs);
    if (n <= 16)
        Log("  pipeline library created (%zu B blob) hr=%08lx", static_cast<size_t>(len), static_cast<unsigned long>(hr));
    if (SUCCEEDED(hr) && out && *out)
        HookLibrary(*out);
    return hr;
}

// ---------------------------------------------------------------- installing
CRITICAL_SECTION g_hookLock;

bool Detour(void* impl, void* hook, void** orig, const char* what)
{
    *orig = impl;
    DetourTransactionBegin();
    DetourUpdateThread(GetCurrentThread());
    DetourAttach(orig, hook);
    const LONG err = DetourTransactionCommit();
    Log("  detoured %-36s impl %p (%s)", what, impl, err == NO_ERROR ? "ok" : "FAILED");
    if (err != NO_ERROR)
        *orig = nullptr;
    return err == NO_ERROR;
}

// One implementation per slot is detoured; a later vtable whose slot points elsewhere is reported.
void HookSlot(void** vt, size_t slot, void* hook, void** orig, const char* what)
{
    void* impl = vt[slot];
    if (impl == hook)
        return;
    if (!*orig)
    {
        Detour(impl, hook, orig, what);
        return;
    }
}

void* g_implSetPso = nullptr;

void HookLibrary(void* lib)
{
    EnterCriticalSection(&g_hookLock);
    void** vt = *static_cast<void***>(lib);
    if (!o_loadG)
    {
        HookSlot(vt, 9, reinterpret_cast<void*>(&H_LoadG), reinterpret_cast<void**>(&o_loadG), "Library::LoadGraphicsPipeline");
        HookSlot(vt, 10, reinterpret_cast<void*>(&H_LoadC), reinterpret_cast<void**>(&o_loadC), "Library::LoadComputePipeline");
        ID3D12PipelineLibrary1* l1 = nullptr;
        if (SUCCEEDED(static_cast<IUnknown*>(lib)->QueryInterface(IID_PPV_ARGS(&l1))) && l1)
        {
            HookSlot(*reinterpret_cast<void***>(l1), 13, reinterpret_cast<void*>(&H_LoadP), reinterpret_cast<void**>(&o_loadP),
                     "Library1::LoadPipeline");
            l1->Release();
        }
    }
    LeaveCriticalSection(&g_hookLock);
}

void HookList(ID3D12GraphicsCommandList* l)
{
    void** v = *reinterpret_cast<void***>(l);
    HookSlot(v, 9, reinterpret_cast<void*>(&H_Close), reinterpret_cast<void**>(&o_close), "List::Close");
    HookSlot(v, 10, reinterpret_cast<void*>(&H_Reset), reinterpret_cast<void**>(&o_reset), "List::Reset");
    HookSlot(v, 12, reinterpret_cast<void*>(&H_Draw), reinterpret_cast<void**>(&o_draw), "List::DrawInstanced");
    HookSlot(v, 13, reinterpret_cast<void*>(&H_DrawIdx), reinterpret_cast<void**>(&o_drawIdx), "List::DrawIndexedInstanced");
    HookSlot(v, 14, reinterpret_cast<void*>(&H_Dispatch), reinterpret_cast<void**>(&o_dispatch), "List::Dispatch");
    HookSlot(v, 24, reinterpret_cast<void*>(&H_StencilRef), reinterpret_cast<void**>(&o_stencilRef), "List::OMSetStencilRef");
    HookSlot(v, 25, reinterpret_cast<void*>(&H_SetPso), reinterpret_cast<void**>(&o_setPso), "List::SetPipelineState");
    HookSlot(v, 56, reinterpret_cast<void*>(&H_SetMarker), reinterpret_cast<void**>(&o_setMarker), "List::SetMarker");
    HookSlot(v, 57, reinterpret_cast<void*>(&H_BeginEvent), reinterpret_cast<void**>(&o_beginEvent), "List::BeginEvent");
    HookSlot(v, 58, reinterpret_cast<void*>(&H_EndEvent), reinterpret_cast<void**>(&o_endEvent), "List::EndEvent");
    HookSlot(v, 59, reinterpret_cast<void*>(&H_ExecInd), reinterpret_cast<void**>(&o_execInd), "List::ExecuteIndirect");
}

bool InstallHooks()
{
    IDXGIFactory6* factory = nullptr;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory))))
    {
        Log("  CreateDXGIFactory2 failed");
        return false;
    }
    ID3D12Device* dev = nullptr;
    IDXGIAdapter1* ad = nullptr;
    for (UINT i = 0; !dev && factory->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, IID_PPV_ARGS(&ad)) !=
                         DXGI_ERROR_NOT_FOUND;
         ++i)
    {
        DXGI_ADAPTER_DESC1 d {};
        ad->GetDesc1(&d);
        if (!(d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))
            D3D12CreateDevice(ad, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&dev));
        ad->Release();
    }
    factory->Release();
    if (!dev)
    {
        Log("  no D3D12 device - not hooking");
        return false;
    }
    EnterCriticalSection(&g_hookLock);
    const D3D12_COMMAND_LIST_TYPE types[] = { D3D12_COMMAND_LIST_TYPE_DIRECT, D3D12_COMMAND_LIST_TYPE_COMPUTE,
                                              D3D12_COMMAND_LIST_TYPE_BUNDLE };
    for (auto t : types)
    {
        ID3D12CommandAllocator* a = nullptr;
        ID3D12GraphicsCommandList* l = nullptr;
        if (SUCCEEDED(dev->CreateCommandAllocator(t, IID_PPV_ARGS(&a))) && SUCCEEDED(dev->CreateCommandList(0, t, a, nullptr, IID_PPV_ARGS(&l))))
        {
            void** v = *reinterpret_cast<void***>(l);
            // a second list type with different implementations would not be seen: say so
            if (g_implSetPso && v[25] != g_implSetPso)
                Log("  list type %d: SetPipelineState impl %p differs from the detoured %p - its calls are not seen", int(t), v[25], g_implSetPso);
            if (!g_implSetPso)
                g_implSetPso = v[25];
            HookList(l);
            l->Close();
        }
        if (l)
            l->Release();
        if (a)
            a->Release();
    }
    void** dv = *reinterpret_cast<void***>(dev);
    HookSlot(dv, 10, reinterpret_cast<void*>(&H_CreateGpso), reinterpret_cast<void**>(&o_createGpso), "Device::CreateGraphicsPipelineState");
    HookSlot(dv, 11, reinterpret_cast<void*>(&H_CreateCpso), reinterpret_cast<void**>(&o_createCpso), "Device::CreateComputePipelineState");
    ID3D12Device1* d1 = nullptr;
    if (SUCCEEDED(dev->QueryInterface(IID_PPV_ARGS(&d1))))
    {
        HookSlot(*reinterpret_cast<void***>(d1), 44, reinterpret_cast<void*>(&H_CreateLib), reinterpret_cast<void**>(&o_createLib),
                 "Device1::CreatePipelineLibrary");
        d1->Release();
    }
    ID3D12Device2* d2 = nullptr;
    if (SUCCEEDED(dev->QueryInterface(IID_PPV_ARGS(&d2))))
    {
        HookSlot(*reinterpret_cast<void***>(d2), 47, reinterpret_cast<void*>(&H_CreatePso), reinterpret_cast<void**>(&o_createPso),
                 "Device2::CreatePipelineState");
        d2->Release();
    }
    ID3D12CommandQueue* q = nullptr;
    D3D12_COMMAND_QUEUE_DESC qd { D3D12_COMMAND_LIST_TYPE_DIRECT };
    if (SUCCEEDED(dev->CreateCommandQueue(&qd, IID_PPV_ARGS(&q))))
    {
        HookSlot(*reinterpret_cast<void***>(q), 10, reinterpret_cast<void*>(&H_Exec), reinterpret_cast<void**>(&o_exec),
                 "Queue::ExecuteCommandLists");
        q->Release();
    }
    LeaveCriticalSection(&g_hookLock);
    // The device is not released: its implementations stay detoured for the life of the process.
    return true;
}

void OpenWindow(const char* why)
{
    InterlockedIncrement(&g_winNo);
    g_winLines = 0;
    Log("W open #%ld (%s) %d ms", g_winNo, why, g_windowMs);
    InterlockedExchange(&g_win, 1);
}

void CloseWindow()
{
    InterlockedExchange(&g_win, 0);
    Log("W close #%ld lines=%ld%s", g_winNo, g_winLines, g_winLines > g_maxWindowLines ? " (budget hit)" : "");
}

DWORD WINAPI Worker(LPVOID)
{
    LoadKnown();
    Log("  %d static shader hashes loaded from %S", g_nKn, g_known);
    for (int i = 0; i < 2400 && !GetModuleHandleW(L"d3d12.dll"); ++i)
        Sleep(25);
    if (!InstallHooks())
    {
        Flush();
        return 0;
    }
    Log("  hooks installed");
    Flush();
    LARGE_INTEGER start;
    QueryPerformanceCounter(&start);
    if (g_windowOnStart)
        OpenWindow("start");
    double winEnd = g_windowOnStart ? double(g_windowMs) : -1.0, nextAuto = g_autoFirst > 0 ? g_autoFirst * 1000.0 : -1.0;
    double lastFlush = 0, lastStat = 0;
    for (;;)
    {
        Sleep(20);
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        const double ms = 1000.0 * double(now.QuadPart - start.QuadPart) / double(g_freq.QuadPart);
        if (g_win && ms >= winEnd)
            CloseWindow();
        if (!g_win)
        {
            if (GetFileAttributesW(g_trigger) != INVALID_FILE_ATTRIBUTES)
            {
                DeleteFileW(g_trigger);
                OpenWindow("trigger");
                winEnd = ms + g_windowMs;
            }
            else if (nextAuto >= 0 && ms >= nextAuto)
            {
                OpenWindow("auto");
                winEnd = ms + g_windowMs;
                nextAuto = g_autoEvery > 0 ? ms + g_autoEvery * 1000.0 : -1.0;
            }
        }
        if (ms - lastStat >= 10000)
        {
            lastStat = ms;
            Log("S psos=%ld gfx=%ld cs=%ld skin=%ld dumped=%ld libs=%ld libloads=%ld tablefull=%ld dropped=%ld", g_nPso, g_nGfx, g_nCs,
                g_nSkin, g_nDumped, g_libs, g_libLoads, g_psoFull, g_dropped);
        }
        if (ms - lastFlush >= 1000 || (!g_win && g_used > (kLogBytes >> 2)))
        {
            lastFlush = ms;
            Flush();
        }
    }
}

}  // namespace

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID)
{
    if (reason != DLL_PROCESS_ATTACH)
        return TRUE;
    DisableThreadLibraryCalls(module);
    InitializeCriticalSection(&g_logLock);
    InitializeCriticalSection(&g_flushLock);
    InitializeCriticalSection(&g_psoLock);
    InitializeCriticalSection(&g_dumpLock);
    InitializeCriticalSection(&g_hookLock);
    QueryPerformanceFrequency(&g_freq);
    QueryPerformanceCounter(&g_t0);
    g_buf[0] = static_cast<char*>(VirtualAlloc(nullptr, kLogBytes, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    g_buf[1] = static_cast<char*>(VirtualAlloc(nullptr, kLogBytes, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    g_pso = static_cast<PsoRec*>(VirtualAlloc(nullptr, sizeof(PsoRec) * kPsoSlots, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    g_dumped = static_cast<uint64_t*>(VirtualAlloc(nullptr, sizeof(uint64_t) << kDumpBits, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    g_ls = static_cast<ListSt*>(VirtualAlloc(nullptr, sizeof(ListSt) << kListBits, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    if (!g_buf[0] || !g_buf[1] || !g_pso || !g_dumped || !g_ls)
        return TRUE;
    GetModuleFileNameW(module, g_dir, MAX_PATH);
    if (wchar_t* s = wcsrchr(g_dir, L'\\'))
        *s = 0;
    LoadConfig();
    DeleteFileW(g_logPath);
    DeleteFileW(g_trigger);
    Log("SkinCap - NBA skin/SSS pipeline capture (ms since load in column 1); out=%S", g_out);
    if (HANDLE t = CreateThread(nullptr, 0, Worker, nullptr, 0, nullptr))
        CloseHandle(t);
    return TRUE;
}
