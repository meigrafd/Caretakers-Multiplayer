// CoopSyncNative: gives Lua a way out of the game process without a file.
//   CoopNativeSend(text) -> true, or false when the buffer is full
//   CoopNativeRecv()     -> text, or nil when nothing came
//   CoopNativeTime()     -> microseconds, for measuring
// It calls nothing in the game and starts no thread. Nothing here may throw:
// UE4SS turns an exception into a Lua error.
#include <mutex>

#include <Windows.h>

#include "ring.hpp"
#include "ue4ss_abi.hpp"

using RC::Lua;

namespace
{
    constexpr auto LUA_MOD = L"CoopSyncNative";
    constexpr auto MAP_NAME = L"Local\\CoopSyncNative";
    constexpr auto WAKE_NAME = L"Local\\CoopSyncNative.wake";

    HANDLE g_map{};
    HANDLE g_wake{};
    coopsync::Shared* g_shared{};
    // A ring has one writer and one reader. Lua runs on one thread at a time in
    // UE4SS, but not always on the same one.
    std::mutex g_mutex;
    std::string g_in;

    void open()
    {
        g_map = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(coopsync::Shared), MAP_NAME);
        if (g_map) g_shared = static_cast<coopsync::Shared*>(MapViewOfFile(g_map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(coopsync::Shared)));
        g_wake = CreateEventW(nullptr, FALSE, FALSE, WAKE_NAME);
        if (!g_shared) return;
        // The peer may still hold the memory of the game's last run: what it
        // wrote for that one is not for this one.
        g_shared->toGame.skip();
        g_shared->starts.fetch_add(1);
        g_shared->magic.store(coopsync::MAGIC, std::memory_order_release);
    }

    void close()
    {
        if (g_shared) UnmapViewOfFile(g_shared);
        if (g_map) CloseHandle(g_map);
        if (g_wake) CloseHandle(g_wake);
        g_shared = nullptr;
        g_map = g_wake = nullptr;
    }

    int send(const Lua& lua)
    {
        bool sent = false;
        if (lua.is_string())
        {
            // The text lives in Lua: used at once, before Lua runs again.
            const auto text = lua.get_string();
            std::lock_guard lock{g_mutex};
            sent = g_shared && g_shared->toPeer.write(text);
            if (sent && g_wake) SetEvent(g_wake);
        }
        lua.set_bool(sent);
        return 1;
    }

    int recv(const Lua& lua)
    {
        std::lock_guard lock{g_mutex};
        g_in.clear();
        if (g_shared) g_shared->toGame.read(g_in);
        if (g_in.empty()) lua.set_nil();
        else lua.set_string(g_in.data(), g_in.size());
        return 1;
    }

    int time(const Lua& lua)
    {
        LARGE_INTEGER now, perSecond;
        QueryPerformanceCounter(&now);
        QueryPerformanceFrequency(&perSecond);
        lua.set_number(static_cast<double>(now.QuadPart) * 1e6 / static_cast<double>(perSecond.QuadPart));
        return 1;
    }

    class CoopSyncNative final : public RC::CppUserModBase
    {
      public:
        CoopSyncNative()
        {
            ModName = LUA_MOD;
            ModVersion = L"0.1";
            g_in.reserve(coopsync::RING_BYTES);
            open();
        }

        ~CoopSyncNative() override
        {
            close();
        }

        using CppUserModBase::on_lua_start;
        // Called before the Lua mod's main.lua runs. All its states share their
        // globals, so one registration serves hooks and timers as well.
        auto on_lua_start(RC::StringViewType mod, Lua& lua, Lua&, Lua&, Lua*) -> void override
        {
            if (mod != LUA_MOD) return;
            lua.register_function("CoopNativeSend", &send);
            lua.register_function("CoopNativeRecv", &recv);
            lua.register_function("CoopNativeTime", &time);
        }
    };
} // namespace

extern "C" __declspec(dllexport) RC::CppUserModBase* start_mod()
{
    return new CoopSyncNative();
}

extern "C" __declspec(dllexport) void uninstall_mod(RC::CppUserModBase* mod)
{
    delete mod;
}
