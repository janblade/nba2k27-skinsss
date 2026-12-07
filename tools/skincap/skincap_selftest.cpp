// skincap_selftest.exe <SkinCap.dll> <scratch dir>
// Loads the plugin into this throwaway process and drives every path it records; exit 0 = all checks pass.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <d3d12.h>
#include <d3dcompiler.h>
#include <dxgi1_6.h>

#include <cstdio>
#include <cstring>
#include <string>

#pragma comment(lib, "d3d12.lib")
#pragma comment(lib, "dxgi.lib")
#pragma comment(lib, "d3dcompiler.lib")

static int g_fail = 0;
static void Check(bool ok, const char* what)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", what);
    g_fail += !ok;
}

static ID3DBlob* Compile(const char* src, const char* target)
{
    ID3DBlob* b = nullptr;
    ID3DBlob* e = nullptr;
    if (FAILED(D3DCompile(src, strlen(src), nullptr, nullptr, nullptr, "main", target, 0, 0, &b, &e)))
    {
        printf("compile %s: %s\n", target, e ? static_cast<const char*>(e->GetBufferPointer()) : "?");
        exit(2);
    }
    return b;
}

static std::string Hash(ID3DBlob* b)
{
    const unsigned char* p = static_cast<const unsigned char*>(b->GetBufferPointer());
    char h[33];
    for (int i = 0; i < 16; ++i)
        sprintf_s(h + 2 * i, 3, "%02x", p[4 + i]);
    return h;
}

static std::string ReadAll(const std::string& path)
{
    FILE* f = nullptr;
    std::string s;
    if (fopen_s(&f, path.c_str(), "rb") || !f)
        return s;
    char buf[65536];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0)
        s.append(buf, n);
    fclose(f);
    return s;
}

static bool Has(const std::string& log, const char* a, const char* b = nullptr, const char* c = nullptr)
{
    size_t pos = 0;
    while ((pos = log.find('\n', pos)) != std::string::npos)
    {
        const size_t start = pos + 1;
        size_t end = log.find('\n', start);
        if (end == std::string::npos)
            end = log.size();
        const std::string line = log.substr(start, end - start);
        if (line.find(a) != std::string::npos && (!b || line.find(b) != std::string::npos) && (!c || line.find(c) != std::string::npos))
            return true;
        pos = start;
    }
    return false;
}

int main(int argc, char** argv)
{
    if (argc < 3)
    {
        printf("usage: skincap_selftest <SkinCap.dll> <scratch dir>\n");
        return 2;
    }
    const std::string dir = argv[2];
    CreateDirectoryA(dir.c_str(), nullptr);

    ID3DBlob* vs = Compile("float4 main(uint id : SV_VertexID) : SV_Position { return float4((id & 1) * 2 - 1, (id >> 1) * 2 - 1, 0.5, 1); }", "vs_5_0");
    ID3DBlob* ps = Compile("float4 main() : SV_Target { return float4(1, 0, 1, 1); }", "ps_5_0");
    ID3DBlob* cs = Compile("RWBuffer<uint> o : register(u0); [numthreads(8,8,1)] void main(uint3 t : SV_DispatchThreadID) { if (t.x == 9999) o[0] = 1; }", "cs_5_0");

    // known list: the PS is "skin", the VS static, the CS unknown (must be dumped)
    {
        FILE* f = nullptr;
        fopen_s(&f, (dir + "\\t.known").c_str(), "wb");
        fprintf(f, "%s 1111111111111111 PS skin\n%s 2222222222222222 VS -\n", Hash(ps).c_str(), Hash(vs).c_str());
        fclose(f);
        fopen_s(&f, (dir + "\\t.ini").c_str(), "wb");
        fprintf(f, "out=%s\nknown=%s\\t.known\nwindow_ms=4000\nwindow_on_start=1\n", dir.c_str(), dir.c_str());
        fclose(f);
        DeleteFileA((dir + "\\shaders\\" + Hash(cs) + ".cs.dxbc").c_str());
    }
    SetEnvironmentVariableA("SKINCAP_INI", (dir + "\\t.ini").c_str());
    // D3D12 must be loaded for the plugin's worker to hook
    LoadLibraryA("d3d12.dll");
    if (!LoadLibraryA(argv[1]))
    {
        printf("LoadLibrary %s failed (%lu)\n", argv[1], GetLastError());
        return 2;
    }
    const std::string logPath = dir + "\\SkinCap.log";
    for (int i = 0; i < 200 && !Has(ReadAll(logPath), "W open"); ++i)
        Sleep(50);
    Check(Has(ReadAll(logPath), "hooks installed"), "hooks installed");

    ID3D12Device* dev = nullptr;
    if (FAILED(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&dev))))
        return 2;

    D3D12_DESCRIPTOR_RANGE range { D3D12_DESCRIPTOR_RANGE_TYPE_UAV, 1, 0, 0, 0 };
    D3D12_ROOT_PARAMETER param {};
    param.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    param.DescriptorTable = { 1, &range };
    D3D12_ROOT_SIGNATURE_DESC rsd { 1, &param, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE };
    ID3DBlob* rsb = nullptr;
    D3D12SerializeRootSignature(&rsd, D3D_ROOT_SIGNATURE_VERSION_1, &rsb, nullptr);
    ID3D12RootSignature* rs = nullptr;
    dev->CreateRootSignature(0, rsb->GetBufferPointer(), rsb->GetBufferSize(), IID_PPV_ARGS(&rs));

    D3D12_GRAPHICS_PIPELINE_STATE_DESC gd {};
    gd.pRootSignature = rs;
    gd.VS = { vs->GetBufferPointer(), vs->GetBufferSize() };
    gd.PS = { ps->GetBufferPointer(), ps->GetBufferSize() };
    gd.BlendState.RenderTarget[0].RenderTargetWriteMask = 0xF;
    gd.SampleMask = ~0u;
    gd.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    gd.RasterizerState.CullMode = D3D12_CULL_MODE_BACK;
    gd.RasterizerState.FrontCounterClockwise = TRUE;
    gd.DepthStencilState.DepthEnable = TRUE;
    gd.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    gd.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
    gd.DepthStencilState.StencilEnable = TRUE;
    gd.DepthStencilState.StencilReadMask = 0x40;
    gd.DepthStencilState.StencilWriteMask = 0xBF;
    gd.DepthStencilState.FrontFace = { D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_REPLACE, D3D12_COMPARISON_FUNC_ALWAYS };
    gd.DepthStencilState.BackFace = gd.DepthStencilState.FrontFace;
    gd.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    gd.NumRenderTargets = 1;
    gd.RTVFormats[0] = DXGI_FORMAT_R11G11B10_FLOAT;
    gd.DSVFormat = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;
    gd.SampleDesc.Count = 1;
    ID3D12PipelineState* gpso = nullptr;
    Check(SUCCEEDED(dev->CreateGraphicsPipelineState(&gd, IID_PPV_ARGS(&gpso))), "create graphics PSO");

    // compute through a pipeline-state stream (root signature + CS)
    struct alignas(void*) RsSub { D3D12_PIPELINE_STATE_SUBOBJECT_TYPE t; ID3D12RootSignature* p; };
    struct alignas(void*) CsSub { D3D12_PIPELINE_STATE_SUBOBJECT_TYPE t; D3D12_SHADER_BYTECODE b; };
    struct { RsSub rs; CsSub cs; } stream { { D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_ROOT_SIGNATURE, rs },
                                            { D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_CS, { cs->GetBufferPointer(), cs->GetBufferSize() } } };
    D3D12_PIPELINE_STATE_STREAM_DESC sd { sizeof(stream), &stream };
    ID3D12Device2* dev2 = nullptr;
    dev->QueryInterface(IID_PPV_ARGS(&dev2));
    ID3D12PipelineState* cpso = nullptr;
    Check(dev2 && SUCCEEDED(dev2->CreatePipelineState(&sd, IID_PPV_ARGS(&cpso))), "create stream compute PSO");

    // pipeline library: store the graphics PSO, load it back
    ID3D12Device1* dev1 = nullptr;
    dev->QueryInterface(IID_PPV_ARGS(&dev1));
    ID3D12PipelineLibrary* lib = nullptr;
    ID3D12PipelineState* lpso = nullptr;
    bool libOk = dev1 && SUCCEEDED(dev1->CreatePipelineLibrary(nullptr, 0, IID_PPV_ARGS(&lib))) &&
                 SUCCEEDED(lib->StorePipeline(L"skin", gpso)) && SUCCEEDED(lib->LoadGraphicsPipeline(L"skin", &gd, IID_PPV_ARGS(&lpso)));
    Check(libOk, "pipeline library store + load (driver support)");

    ID3D12CommandQueue* q = nullptr;
    D3D12_COMMAND_QUEUE_DESC qd { D3D12_COMMAND_LIST_TYPE_DIRECT };
    dev->CreateCommandQueue(&qd, IID_PPV_ARGS(&q));
    ID3D12CommandAllocator* a = nullptr;
    dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&a));
    ID3D12GraphicsCommandList* l = nullptr;
    dev->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, a, nullptr, IID_PPV_ARGS(&l));
    l->Close();
    l->Reset(a, nullptr);

    // a 64x64 RT + D32S8 so the draws are legal
    D3D12_HEAP_PROPERTIES hp { D3D12_HEAP_TYPE_DEFAULT };
    D3D12_RESOURCE_DESC rd {};
    rd.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    rd.Width = 64;
    rd.Height = 64;
    rd.DepthOrArraySize = 1;
    rd.MipLevels = 1;
    rd.SampleDesc.Count = 1;
    rd.Format = DXGI_FORMAT_R11G11B10_FLOAT;
    rd.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
    ID3D12Resource *rt = nullptr, *ds = nullptr, *ub = nullptr;
    dev->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &rd, D3D12_RESOURCE_STATE_RENDER_TARGET, nullptr, IID_PPV_ARGS(&rt));
    rd.Format = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;
    rd.Flags = D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
    dev->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &rd, D3D12_RESOURCE_STATE_DEPTH_WRITE, nullptr, IID_PPV_ARGS(&ds));
    D3D12_RESOURCE_DESC bd {};
    bd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    bd.Width = 256;
    bd.Height = 1;
    bd.DepthOrArraySize = 1;
    bd.MipLevels = 1;
    bd.SampleDesc.Count = 1;
    bd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    bd.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    dev->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &bd, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, nullptr, IID_PPV_ARGS(&ub));
    ID3D12DescriptorHeap *rtvH = nullptr, *dsvH = nullptr, *uavH = nullptr;
    D3D12_DESCRIPTOR_HEAP_DESC hd { D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1 };
    dev->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&rtvH));
    hd.Type = D3D12_DESCRIPTOR_HEAP_TYPE_DSV;
    dev->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&dsvH));
    hd = { D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE };
    dev->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&uavH));
    dev->CreateRenderTargetView(rt, nullptr, rtvH->GetCPUDescriptorHandleForHeapStart());
    dev->CreateDepthStencilView(ds, nullptr, dsvH->GetCPUDescriptorHandleForHeapStart());
    D3D12_UNORDERED_ACCESS_VIEW_DESC ud {};
    ud.Format = DXGI_FORMAT_R32_UINT;
    ud.ViewDimension = D3D12_UAV_DIMENSION_BUFFER;
    ud.Buffer.NumElements = 64;
    dev->CreateUnorderedAccessView(ub, nullptr, &ud, uavH->GetCPUDescriptorHandleForHeapStart());

    const D3D12_CPU_DESCRIPTOR_HANDLE rtv = rtvH->GetCPUDescriptorHandleForHeapStart(), dsv = dsvH->GetCPUDescriptorHandleForHeapStart();
    D3D12_VIEWPORT vp { 0, 0, 64, 64, 0, 1 };
    D3D12_RECT sc { 0, 0, 64, 64 };
    l->OMSetRenderTargets(1, &rtv, FALSE, &dsv);
    l->RSSetViewports(1, &vp);
    l->RSSetScissorRects(1, &sc);
    l->SetGraphicsRootSignature(rs);
    l->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
    const char ev[] = "SkinPass";
    l->BeginEvent(1, ev, sizeof(ev));
    l->SetPipelineState(gpso);
    l->OMSetStencilRef(32);
    l->DrawInstanced(4, 1, 0, 0);
    l->DrawInstanced(4, 2, 0, 0);
    l->EndEvent();
    l->SetPipelineState(cpso);
    l->SetDescriptorHeaps(1, &uavH);
    l->SetComputeRootSignature(rs);
    l->SetComputeRootDescriptorTable(0, uavH->GetGPUDescriptorHandleForHeapStart());
    l->Dispatch(4, 2, 1);
    l->Close();
    ID3D12CommandList* lists[] = { l };
    q->ExecuteCommandLists(1, lists);
    ID3D12Fence* fence = nullptr;
    dev->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence));
    q->Signal(fence, 1);
    HANDLE e = CreateEventA(nullptr, FALSE, FALSE, nullptr);
    fence->SetEventOnCompletion(1, e);
    Check(WaitForSingleObject(e, 5000) == WAIT_OBJECT_0, "GPU finished the list");

    // the worker flushes once a second and closes the window after window_ms
    Sleep(5200);
    const std::string log = ReadAll(logPath);
    char p1[64], p2[64];
    sprintf_s(p1, "pso=%p", static_cast<void*>(gpso));
    sprintf_s(p2, "pso=%p", static_cast<void*>(cpso));
    Check(Has(log, "P G", p1, "1111111111111111 skin vs=2222222222222222 rt=1 f=26 dsv=20 z=7/1 st=1 r40 wbf p3"), "graphics PSO: skin tag, formats, stencil");
    Check(Has(log, "P C", p2, ("x" + Hash(cs).substr(0, 16)).c_str()), "stream compute PSO recorded as unknown");
    Check(GetFileAttributesA((dir + "\\shaders\\" + Hash(cs) + ".cs.dxbc").c_str()) != INVALID_FILE_ATTRIBUTES, "unknown CS bytecode dumped");
    Check(GetFileAttributesA((dir + "\\shaders\\" + Hash(ps) + ".ps.dxbc").c_str()) == INVALID_FILE_ATTRIBUTES, "known PS not dumped");
    if (libOk)
        Check(Has(log, "P G", "Library::LoadGraphicsPipeline", "skin"), "library-loaded PSO recorded");
    Check(Has(log, "M ", "begin", "SkinPass"), "PIX marker text");
    Check(Has(log, "R ", "1111111111111111 skin d=2 n=12", "sr=32"), "skin run: 2 draws, 12 vertices, stencil ref 32");
    Check(Has(log, "R ", "C x", "x=1 g=4,2,1"), "compute run: 1 dispatch 4x2x1");
    Check(Has(log, "E ", "n=1:"), "submission recorded");
    Check(Has(log, "W close"), "window closed");
    printf("%s (%d failures) - log %s\n", g_fail ? "SELFTEST FAILED" : "SELFTEST OK", g_fail, logPath.c_str());
    fflush(stdout);
    TerminateProcess(GetCurrentProcess(), g_fail ? 1 : 0);   // the plugin's worker never exits
}
