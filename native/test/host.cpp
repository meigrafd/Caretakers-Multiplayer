// Runs a Lua file with main.dll loaded: host.exe <main.dll> <file.lua>
#include <string>

#include <Windows.h>

extern "C" __declspec(dllimport) int run_host(const wchar_t* dll, const char* script);

int wmain(int argc, wchar_t** argv)
{
    if (argc != 3) return 2;
    char script[MAX_PATH]{};
    WideCharToMultiByte(CP_UTF8, 0, argv[2], -1, script, MAX_PATH, nullptr, nullptr);
    return run_host(argv[1], script);
}
