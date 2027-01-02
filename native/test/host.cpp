// Runs a Lua file with main.dll loaded: host.exe <main.dll> <file.lua>
#include <string>

#include <Windows.h>

extern "C" __declspec(dllimport) int run_host(const wchar_t* dll, const char* script);

// A switch of this program, registered with its name as the game registers it: sea.hpp finds it by
// the code of that call. Read back by FakeSea.
extern "C" __declspec(dllexport) volatile float g_sea = -1.0f;
static bool registered(const wchar_t* name, volatile float* at)
{
    return name && at;
}
static bool (*volatile g_register)(const wchar_t*, volatile float*) = &registered;

int wmain(int argc, wchar_t** argv)
{
    if (argc != 3) return 2;
    if (!g_register(L"r.Water.OverrideWavesTime", &g_sea)) return 3;
    char script[MAX_PATH]{};
    WideCharToMultiByte(CP_UTF8, 0, argv[2], -1, script, MAX_PATH, nullptr, nullptr);
    return run_host(argv[1], script);
}
