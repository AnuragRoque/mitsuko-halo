// Halo screen capture.
// DXGI Desktop Duplication on the GPU that owns the monitor (no cross-GPU copies),
// downscaled on the GPU with mipmaps (averaged in linear light when supported),
// so the CPU only ever reads a tiny image (e.g. 160x90).
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_5.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

template <class T> static void SafeRelease(T*& p) { if (p) { p->Release(); p = nullptr; } }

struct State {
    ID3D11Device* dev = nullptr;
    ID3D11DeviceContext* ctx = nullptr;
    IDXGIOutputDuplication* dup = nullptr;
    ID3D11Texture2D* mip = nullptr;
    ID3D11ShaderResourceView* srv = nullptr;
    ID3D11Texture2D* staging = nullptr;
    UINT fullW = 0, fullH = 0, level = 0, outW = 0, outH = 0;
    int rotation = 0;
    int linearMips = 0;
    wchar_t outputName[32] = {0};
    char adapterName[128] = {0};
    char err[512] = {0};
};
static State g;

static void fail(const char* what, HRESULT hr) {
    snprintf(g.err, sizeof g.err, "%s failed (hr=0x%08lX)", what, (unsigned long)hr);
}

static void release_all() {
    SafeRelease(g.staging);
    SafeRelease(g.srv);
    SafeRelease(g.mip);
    SafeRelease(g.dup);
    SafeRelease(g.ctx);
    SafeRelease(g.dev);
}

extern "C" {

__declspec(dllexport) const char* hc_error() { return g.err; }
__declspec(dllexport) const char* hc_adapter() { return g.adapterName; }
__declspec(dllexport) const wchar_t* hc_output() { return g.outputName; }
__declspec(dllexport) int hc_rotation() { return g.rotation; }
__declspec(dllexport) int hc_linear() { return g.linearMips; }
__declspec(dllexport) void hc_close() { release_all(); }

// name: output device name (e.g. L"\\\\.\\DISPLAY5"), or NULL/empty for the primary monitor.
// target_w: smallest acceptable width of the downscaled image.
// Returns 0 on success, negative on failure (see hc_error()).
__declspec(dllexport) int hc_init(const wchar_t* name, int target_w, int* out_w, int* out_h, int* full_w, int* full_h) {
    release_all();
    g.err[0] = 0;

    IDXGIFactory1* fac = nullptr;
    HRESULT hr = CreateDXGIFactory1(__uuidof(IDXGIFactory1), (void**)&fac);
    if (FAILED(hr)) { fail("CreateDXGIFactory1", hr); return -1; }

    IDXGIAdapter1* chosenA = nullptr;
    IDXGIOutput* chosenO = nullptr;
    IDXGIAdapter1* a = nullptr;
    for (UINT i = 0; !chosenO && fac->EnumAdapters1(i, &a) != DXGI_ERROR_NOT_FOUND; ++i) {
        IDXGIOutput* o = nullptr;
        for (UINT j = 0; a->EnumOutputs(j, &o) != DXGI_ERROR_NOT_FOUND; ++j) {
            DXGI_OUTPUT_DESC d;
            o->GetDesc(&d);
            bool match = (name && name[0])
                ? (_wcsicmp(d.DeviceName, name) == 0)
                : (d.AttachedToDesktop && d.DesktopCoordinates.left == 0 && d.DesktopCoordinates.top == 0);
            if (match) { chosenA = a; chosenA->AddRef(); chosenO = o; break; }
            o->Release();
        }
        a->Release();
    }
    fac->Release();
    if (!chosenO) { snprintf(g.err, sizeof g.err, "monitor not found"); return -2; }

    DXGI_ADAPTER_DESC1 ad;
    chosenA->GetDesc1(&ad);
    WideCharToMultiByte(CP_UTF8, 0, ad.Description, -1, g.adapterName, sizeof g.adapterName, nullptr, nullptr);
    DXGI_OUTPUT_DESC od;
    chosenO->GetDesc(&od);
    wcsncpy(g.outputName, od.DeviceName, 31);

    D3D_FEATURE_LEVEL fls[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_1, D3D_FEATURE_LEVEL_10_0 };
    D3D_FEATURE_LEVEL got;
    hr = D3D11CreateDevice(chosenA, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, fls, 4, D3D11_SDK_VERSION, &g.dev, &got, &g.ctx);
    if (hr == E_INVALIDARG)
        hr = D3D11CreateDevice(chosenA, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, fls + 1, 3, D3D11_SDK_VERSION, &g.dev, &got, &g.ctx);
    chosenA->Release();
    if (FAILED(hr)) { chosenO->Release(); fail("D3D11CreateDevice", hr); return -3; }

    // Prefer DuplicateOutput1 with an 8-bit format: Windows converts HDR desktops for us.
    IDXGIOutput5* o5 = nullptr;
    if (SUCCEEDED(chosenO->QueryInterface(__uuidof(IDXGIOutput5), (void**)&o5))) {
        DXGI_FORMAT fmts[] = { DXGI_FORMAT_B8G8R8A8_UNORM };
        hr = o5->DuplicateOutput1(g.dev, 0, 1, fmts, &g.dup);
        o5->Release();
    }
    if (!g.dup) {
        IDXGIOutput1* o1 = nullptr;
        hr = chosenO->QueryInterface(__uuidof(IDXGIOutput1), (void**)&o1);
        if (SUCCEEDED(hr)) { hr = o1->DuplicateOutput(g.dev, &g.dup); o1->Release(); }
    }
    chosenO->Release();
    if (!g.dup) { fail("DuplicateOutput", hr); release_all(); return -4; }

    DXGI_OUTDUPL_DESC dd;
    g.dup->GetDesc(&dd);
    g.fullW = dd.ModeDesc.Width;
    g.fullH = dd.ModeDesc.Height;
    g.rotation = (int)dd.Rotation;

    UINT w = g.fullW, h = g.fullH, lvl = 0;
    if (target_w < 16) target_w = 16;
    while ((w / 2) >= (UINT)target_w && (h / 2) >= 8) { w /= 2; h /= 2; ++lvl; }
    g.level = lvl; g.outW = w; g.outH = h;

    UINT sup = 0;
    g.linearMips = (SUCCEEDED(g.dev->CheckFormatSupport(DXGI_FORMAT_B8G8R8A8_UNORM_SRGB, &sup)) &&
                    (sup & D3D11_FORMAT_SUPPORT_MIP_AUTOGEN)) ? 1 : 0;

    D3D11_TEXTURE2D_DESC td = {};
    td.Width = g.fullW; td.Height = g.fullH; td.MipLevels = lvl + 1; td.ArraySize = 1;
    td.Format = DXGI_FORMAT_B8G8R8A8_TYPELESS;
    td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_RENDER_TARGET;
    td.MiscFlags = D3D11_RESOURCE_MISC_GENERATE_MIPS;
    hr = g.dev->CreateTexture2D(&td, nullptr, &g.mip);
    if (FAILED(hr)) { fail("CreateTexture2D(mip)", hr); release_all(); return -5; }

    D3D11_SHADER_RESOURCE_VIEW_DESC sd = {};
    sd.Format = g.linearMips ? DXGI_FORMAT_B8G8R8A8_UNORM_SRGB : DXGI_FORMAT_B8G8R8A8_UNORM;
    sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
    sd.Texture2D.MostDetailedMip = 0;
    sd.Texture2D.MipLevels = lvl + 1;
    hr = g.dev->CreateShaderResourceView(g.mip, &sd, &g.srv);
    if (FAILED(hr)) { fail("CreateShaderResourceView", hr); release_all(); return -6; }

    D3D11_TEXTURE2D_DESC st = {};
    st.Width = w; st.Height = h; st.MipLevels = 1; st.ArraySize = 1;
    st.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    st.SampleDesc.Count = 1;
    st.Usage = D3D11_USAGE_STAGING;
    st.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    hr = g.dev->CreateTexture2D(&st, nullptr, &g.staging);
    if (FAILED(hr)) { fail("CreateTexture2D(staging)", hr); release_all(); return -7; }

    if (out_w) *out_w = (int)w;
    if (out_h) *out_h = (int)h;
    if (full_w) *full_w = (int)g.fullW;
    if (full_h) *full_h = (int)g.fullH;
    return 0;
}

// Waits up to timeout_ms for a new desktop image.
// Returns 1 = new image written to buf (outW*outH*4 bytes, BGRA), 0 = nothing new,
// -1 = capture lost (call hc_init again), -2 = unsupported desktop format.
__declspec(dllexport) int hc_grab(int timeout_ms, unsigned char* buf) {
    if (!g.dup) return -1;
    DXGI_OUTDUPL_FRAME_INFO fi;
    IDXGIResource* res = nullptr;
    HRESULT hr = g.dup->AcquireNextFrame((UINT)timeout_ms, &fi, &res);
    if (hr == DXGI_ERROR_WAIT_TIMEOUT) return 0;
    if (FAILED(hr)) { fail("AcquireNextFrame", hr); return -1; }

    int ret = 0;
    if (fi.LastPresentTime.QuadPart != 0 && res) {
        ID3D11Texture2D* tex = nullptr;
        if (SUCCEEDED(res->QueryInterface(__uuidof(ID3D11Texture2D), (void**)&tex))) {
            D3D11_TEXTURE2D_DESC d;
            tex->GetDesc(&d);
            if (d.Width != g.fullW || d.Height != g.fullH) {
                snprintf(g.err, sizeof g.err, "desktop size changed");
                ret = -1;
            } else if (d.Format != DXGI_FORMAT_B8G8R8A8_UNORM) {
                snprintf(g.err, sizeof g.err, "unsupported desktop format %d", (int)d.Format);
                ret = -2;
            } else {
                g.ctx->CopySubresourceRegion(g.mip, 0, 0, 0, 0, tex, 0, nullptr);
                g.ctx->GenerateMips(g.srv);
                g.ctx->CopySubresourceRegion(g.staging, 0, 0, 0, 0, g.mip, g.level, nullptr);
                D3D11_MAPPED_SUBRESOURCE m;
                if (SUCCEEDED(g.ctx->Map(g.staging, 0, D3D11_MAP_READ, 0, &m))) {
                    for (UINT y = 0; y < g.outH; ++y)
                        memcpy(buf + (size_t)y * g.outW * 4, (BYTE*)m.pData + (size_t)y * m.RowPitch, g.outW * 4);
                    g.ctx->Unmap(g.staging, 0);
                    ret = 1;
                }
            }
            tex->Release();
        }
    }
    if (res) res->Release();
    g.dup->ReleaseFrame();
    return ret;
}

}  // extern "C"
