// The test's UE4SS.dll: the real LuaMadeSimple plus the base class and loader.
// main.dll is loaded the way UE4SS/src/Mod/CppMod.cpp does it.
// The order of the virtual functions is compared with UE4SS' header by test.py.
#include <cstdio>
#include <exception>

#include <Windows.h>

#include <LuaMadeSimple/LuaMadeSimple.hpp>

#define RC_ABI_LUA_DECLARED
#define RC_API __declspec(dllexport)
#include "../src/ue4ss_abi.hpp"

namespace RC
{
    CppUserModBase::CppUserModBase() = default;
    CppUserModBase::~CppUserModBase() = default;
    auto CppUserModBase::on_update() -> void {}
    auto CppUserModBase::on_unreal_init() -> void {}
    auto CppUserModBase::on_ui_init() -> void {}
    auto CppUserModBase::on_program_start() -> void {}
    auto CppUserModBase::on_lua_start(StringViewType, Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void {}
    auto CppUserModBase::on_lua_start(Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void {}
    auto CppUserModBase::on_lua_stop(StringViewType, Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void {}
    auto CppUserModBase::on_lua_stop(Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void {}
    auto CppUserModBase::on_dll_load(StringViewType) -> void {}
    auto CppUserModBase::render_tab() -> void {}
    auto CppUserModBase::on_lua_start(StringViewType, Lua&, Lua&, Lua&, Lua*) -> void {}
    auto CppUserModBase::on_lua_start(Lua&, Lua&, Lua&, Lua*) -> void {}
    auto CppUserModBase::on_lua_stop(StringViewType, Lua&, Lua&, Lua&, Lua*) -> void {}
    auto CppUserModBase::on_lua_stop(Lua&, Lua&, Lua&, Lua*) -> void {}
    auto CppUserModBase::on_cpp_mods_loaded() -> void {}
} // namespace RC

using namespace RC;

static int sleep_ms(const Lua& lua)
{
    Sleep(static_cast<DWORD>(lua.get_integer()));
    return 0;
}

extern "C" __declspec(dllexport) int run_host(const wchar_t* dll, const char* script)
{
    const auto module = LoadLibraryExW(dll, nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!module) return std::printf("main.dll not loaded: error %lu\n", GetLastError()), 1;
    const auto start = reinterpret_cast<CppUserModBase* (*)()>(GetProcAddress(module, "start_mod"));
    const auto stop = reinterpret_cast<void (*)(CppUserModBase*)>(GetProcAddress(module, "uninstall_mod"));
    if (!start || !stop) return std::printf("start_mod or uninstall_mod missing\n"), 1;

    int result = 0;
    auto* mod = start();
    try
    {
        auto& lua = LuaMadeSimple::new_state();
        lua.open_all_libs();
        auto& main = lua.new_thread();
        lua_setglobal(lua.get_lua_state(), "mainThread"); // or Lua collects it
        auto& async = lua.new_thread();
        lua_setglobal(lua.get_lua_state(), "asyncThread"); // or Lua collects it
        auto& hook = lua.new_thread();
        lua_setglobal(lua.get_lua_state(), "hookThread"); // or Lua collects it
        main.register_function("Sleep", &sleep_ms);
        mod->on_update();
        mod->on_unreal_init();
        mod->on_lua_start(L"SomeOtherMod", lua, main, async, &hook);
        if (lua_getglobal(lua.get_lua_state(), "CoopNativeSend") != LUA_TNIL) throw std::runtime_error("registered for a foreign mod");
        lua_pop(lua.get_lua_state(), 1);
        std::vector<Lua*> hooks{&hook};
        mod->on_lua_start(L"CoopSyncNative", lua, main, async, &hook);
        mod->on_lua_start(L"CoopSyncNative", lua, main, async, hooks);
        mod->on_lua_start(lua, main, async, &hook);
        mod->on_cpp_mods_loaded();
        hook.execute_string("assert(CoopNativeTime() > 0)"); // hooks have a state of their own
        main.execute_file(script);
        mod->on_lua_stop(L"CoopSyncNative", lua, main, async, &hook);
    }
    catch (std::exception& e)
    {
        std::printf("%s\n", e.what());
        result = 1;
    }
    stop(mod);
    FreeLibrary(module);
    return result;
}
