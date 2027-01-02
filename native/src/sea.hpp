// The clock the sea runs by (waves.lua).
//
// The waves are a function of the place, the weather and the seconds since this
// game loaded its world: another sea in every game, and the boat rides the
// waves of the one that moves it. Unreal's own switch for that clock is the
// console variable r.Water.OverrideWavesTime (below 0: the game's own clock);
// the released game locks it for the console, so its float is set here.
//
//   CoopNativeSeaClock(seconds) -> true; below 0: the game's own clock again
//                                  false: still looked for, ask again
//                                  nil and why: not to be had in this game
//
// Where it is, is asked of the game's own program, no address is written down
// here: the variable is registered with its name and the address of its float
// side by side. So the name is looked for, then the code that uses it, and in
// the instructions around that one the only address in writable memory that
// holds -1, the value of a switch nobody has used. None, or more than one: the
// sea stays as it is. The program is read a slice per call (waves.lua calls
// every frame), some 2 ms each, for about 1.5 s.
//
// Without a word for SILENT ms the game's own clock runs again (guard, from
// UE4SS' update): set once and left alone, the sea would stand still.
#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>

#include <Windows.h>

#include "ue4ss_abi.hpp"

namespace coopsync::sea
{
    constexpr wchar_t NAME[] = L"r.Water.OverrideWavesTime";
    constexpr size_t DATA_SLICE = 8u << 20, CODE_SLICE = 2u << 20;
    constexpr size_t AROUND = 64;            // bytes of code to either side of the name's use
    constexpr size_t LEA = 7;                // lea r64, [rip + d32]
    constexpr ULONGLONG SILENT = 3000;
    constexpr float OWN = -1.0f;

    enum class Step
    {
        Name,
        Code,
        Found,
        None
    };

    struct State
    {
        Step step = Step::Name;
        size_t section = 0, at = 0;
        const uint8_t* name = nullptr;
        volatile float* clock = nullptr;
        bool two = false;
        std::atomic<ULONGLONG> told{0};
    };

    inline State& state()
    {
        static State s;
        return s;
    }

    inline const uint8_t* program()
    {
        return reinterpret_cast<const uint8_t*>(GetModuleHandleW(nullptr));
    }

    inline const IMAGE_SECTION_HEADER* sections(const uint8_t* base, size_t& count)
    {
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
        count = nt->FileHeader.NumberOfSections;
        return IMAGE_FIRST_SECTION(nt);
    }

    // The address an instruction at p loads, or nil when it is no such one.
    inline const uint8_t* loaded(const uint8_t* p)
    {
        if ((p[0] & 0xFB) != 0x48 || p[1] != 0x8D || (p[2] & 0xC7) != 0x05) return nullptr;
        int32_t d;
        std::memcpy(&d, p + 3, sizeof d);
        return p + LEA + d;
    }

    // Is p a float of the program's writable data that holds OWN?
    inline bool unused_switch(const uint8_t* p, const uint8_t* base, const IMAGE_SECTION_HEADER* sec, size_t count)
    {
        if (reinterpret_cast<uintptr_t>(p) % alignof(float)) return false;
        for (size_t i = 0; i < count; ++i)
        {
            const auto* from = base + sec[i].VirtualAddress;
            if (!(sec[i].Characteristics & IMAGE_SCN_MEM_WRITE) || p < from || p + sizeof(float) > from + sec[i].Misc.VirtualSize) continue;
            float v;
            std::memcpy(&v, p, sizeof v);
            return v == OWN;
        }
        return false;
    }

    // The next slice of the search.
    inline void look(State& s)
    {
        const auto* base = program();
        size_t count = 0;
        const auto* sec = sections(base, count);
        const DWORD want = s.step == Step::Name ? IMAGE_SCN_CNT_INITIALIZED_DATA : IMAGE_SCN_MEM_EXECUTE;
        while (s.section < count && !(sec[s.section].Characteristics & want)) ++s.section, s.at = 0;
        if (s.section >= count)
        {
            // All read: no name, or the one float beside it.
            s.step = s.step == Step::Code && s.clock && !s.two ? Step::Found : Step::None;
            return;
        }
        const auto* from = base + sec[s.section].VirtualAddress;
        const size_t size = sec[s.section].Misc.VirtualSize;
        if (s.step == Step::Name)
        {
            const size_t end = s.at + DATA_SLICE < size ? s.at + DATA_SLICE : size;
            for (; s.at < end; s.at += sizeof(wchar_t))
            {
                if (s.at + sizeof NAME > size || *reinterpret_cast<const wchar_t*>(from + s.at) != NAME[0] || std::memcmp(from + s.at, NAME, sizeof NAME)) continue;
                s.name = from + s.at;
                s.step = Step::Code;
                s.section = s.at = 0;
                return;
            }
        }
        else
        {
            const size_t last = size < LEA ? 0 : size - LEA;
            const size_t end = s.at + CODE_SLICE < last ? s.at + CODE_SLICE : last;
            for (; s.at < end; ++s.at)
            {
                if (loaded(from + s.at) != s.name) continue;
                const size_t stop = s.at + AROUND < last ? s.at + AROUND : last;
                for (size_t i = s.at < AROUND ? 0 : s.at - AROUND; i <= stop; ++i)
                {
                    const auto* p = loaded(from + i);
                    if (!p || !unused_switch(p, base, sec, count)) continue;
                    auto* f = reinterpret_cast<volatile float*>(const_cast<uint8_t*>(p));
                    if (s.clock && s.clock != f) s.two = true;
                    s.clock = f;
                }
            }
            if (s.at < last) return;
        }
        if (s.at >= size || s.step == Step::Code) ++s.section, s.at = 0;
    }

    // No C++ object lives in these frames (required by __try).
    inline void look_guarded(State& s)
    {
        __try
        {
            look(s);
        }
        __except (EXCEPTION_EXECUTE_HANDLER)
        {
            s.step = Step::None;
        }
    }

    inline bool write(volatile float* at, float seconds)
    {
        __try
        {
            *at = seconds;
            return true;
        }
        __except (EXCEPTION_EXECUTE_HANDLER)
        {
            return false;
        }
    }

    inline void own_clock()
    {
        auto& s = state();
        if (s.told.exchange(0)) write(s.clock, OWN);
    }

    // UE4SS' update, on its own thread.
    inline void guard()
    {
        const auto told = state().told.load();
        if (told && GetTickCount64() - told > SILENT) own_clock();
    }

    inline int clock(const RC::Lua& lua)
    {
        auto& s = state();
        const double t = lua.is_number() ? lua.get_number() : -1.0;
        if (!(t >= 0 && t < 1e7))
        {
            own_clock();
            lua.set_bool(true);
            return 1;
        }
        if (s.step == Step::Name || s.step == Step::Code)
        {
            look_guarded(s);
            lua.set_bool(false);
            return 1;
        }
        const char* why = s.step == Step::None ? "its switch is not in this program" : nullptr;
        if (!why)
        {
            s.told = GetTickCount64();
            if (write(s.clock, static_cast<float>(t)))
            {
                lua.set_bool(true);
                return 1;
            }
            why = "its switch cannot be set";
        }
        lua.set_nil();
        lua.set_string(why, std::strlen(why));
        return 2;
    }

    inline void register_all(const RC::Lua& lua)
    {
        lua.register_function("CoopNativeSeaClock", &clock);
    }
} // namespace coopsync::sea
