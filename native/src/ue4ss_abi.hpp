// The part of UE4SS v4.0.0 (30afe5ff) this mod uses, declared by hand so the
// build needs no UE4SS source tree. Names and signatures are checked by the
// linker against ue4ss.def, and that file against the real UE4SS.dll by
// build.py. The order of the virtual functions is NOT checked by the linker:
// it must stay the one of UE4SS/include/Mod/CppUserModBase.hpp.
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

#ifndef RC_API
#define RC_API __declspec(dllimport)
#endif

namespace RC
{
#ifndef RC_ABI_LUA_DECLARED // the test brings the real class
    namespace LuaMadeSimple
    {
        // Only ever used by reference: its layout is not needed.
        class Lua
        {
          public:
            using LuaFunction = int (*)(const Lua&);

            RC_API auto register_function(const std::string& name, const LuaFunction&) const -> void;
            [[nodiscard]] RC_API auto is_string(int32_t force_index = 1) const -> bool;
            // Reads up to the first zero byte and takes the value off the stack.
            [[nodiscard]] RC_API auto get_string(int32_t force_index = 1) const -> std::string_view;
            RC_API auto set_string(const char* str, size_t len) const -> void;
            RC_API auto set_number(double number) const -> void;
            RC_API auto set_bool(bool value) const -> void;
            RC_API auto set_nil() const -> void;
        };
    } // namespace LuaMadeSimple
#endif

    namespace GUI
    {
        class GUITab;
    }

    using Lua = LuaMadeSimple::Lua;
    using StringViewType = std::wstring_view;

    class CppUserModBase
    {
      protected:
        std::vector<std::shared_ptr<GUI::GUITab>> GUITabs{};

      public:
        std::wstring ModName{};
        std::wstring ModVersion{};
        std::wstring ModDescription{};
        std::wstring ModAuthors{};
        std::wstring ModIntendedSDKVersion{};

        RC_API CppUserModBase();
        RC_API virtual ~CppUserModBase();

        RC_API virtual auto on_update() -> void;
        RC_API virtual auto on_unreal_init() -> void;
        RC_API virtual auto on_ui_init() -> void;
        RC_API virtual auto on_program_start() -> void;
        RC_API virtual auto on_lua_start(StringViewType, Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void;
        RC_API virtual auto on_lua_start(Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void;
        RC_API virtual auto on_lua_stop(StringViewType, Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void;
        RC_API virtual auto on_lua_stop(Lua&, Lua&, Lua&, std::vector<Lua*>&) -> void;
        RC_API virtual auto on_dll_load(StringViewType) -> void;
        RC_API virtual auto render_tab() -> void;
        RC_API virtual auto on_lua_start(StringViewType, Lua&, Lua&, Lua&, Lua*) -> void;
        RC_API virtual auto on_lua_start(Lua&, Lua&, Lua&, Lua*) -> void;
        RC_API virtual auto on_lua_stop(StringViewType, Lua&, Lua&, Lua&, Lua*) -> void;
        RC_API virtual auto on_lua_stop(Lua&, Lua&, Lua&, Lua*) -> void;
        RC_API virtual auto on_cpp_mods_loaded() -> void;
    };
} // namespace RC
