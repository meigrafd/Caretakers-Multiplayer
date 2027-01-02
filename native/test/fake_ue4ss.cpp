// The test's UE4SS.dll: the real LuaMadeSimple plus the base class and loader.
// main.dll is loaded the way UE4SS/src/Mod/CppMod.cpp does it.
// The order of the virtual functions is compared with UE4SS' header by test.py.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <chrono>
#include <exception>
#include <map>
#include <string>
#include <utility>
#include <stdexcept>
#include <thread>
#include <vector>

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

// The game's objects, as objects.hpp sees them: classes with the setters'
// parameter blocks laid out as in Voyage's dump (Engine.hpp), weak pointers
// by index and serial number, and a record of what ProcessEvent was given.
namespace RC::Unreal
{
    struct FakeField
    {
        FField* next;
        std::wstring name;
        int32_t offset;
        int32_t size;
        int32_t dim = 1;
        uint64_t flags = 0; // EPropertyFlags
        struct FakeClass* st = nullptr; // a struct's own fields (proptext.hpp)
        bool word = false;              // characters in place, at most size / 2
    };
    struct FakeObject
    {
        int32_t index;
        UClass* cls;
        uint32_t name = 0;   // FName comparison index of the object's name
        uint32_t flags = 0;  // EObjectFlags
        FakeObject* outer = nullptr;
        int32_t internal = 0; // EInternalObjectFlags
    };
    // An actor with room for its properties (offsets as in Voyage's dump).
    struct FakeActor
    {
        FakeObject base;
        unsigned char mem[0x400]{};
    };
    constexpr int32_t AUTO_POSSESS = 0x2B9, LIFE_SPAN = 0x64;
    struct FakeFunction
    {
        FakeObject base;
        FField* first;
        uint16_t parms;
        std::wstring name;
    };
    // base and first as in FakeFunction: both are read as a UStruct.
    struct FakeClass
    {
        FakeObject base;
        FField* first = nullptr;
        std::vector<FakeFunction*> fns;
        FakeClass* super = nullptr;
        std::wstring cname;
        std::vector<FakeField*> props;
    };
    struct FakeFrame
    {
        UFunction* node;
        uint8_t* code = nullptr;
        uint8_t* locals = nullptr;
        UObject* object = nullptr;
    };
    static std::map<int32_t, std::pair<UFunction*, UnrealScriptFunctionCallable>> g_fnHooks, g_fnPost;
    static int32_t g_nextFnHook = 1;

    static std::vector<FakeObject*> g_objs;
    static std::vector<int32_t> g_serials;
    static std::vector<std::pair<std::wstring, FakeObject*>> g_named;
    static int g_calls = 0, g_finds = 0;
    static std::map<uint32_t, std::wstring> g_names;
    static uint32_t g_nextName = 1000;
    static std::map<std::wstring, FakeObject*> g_paths;
    static int g_pathFinds = 0;
    static bool g_hashTables = true, g_processEvent = true;
    // What the two spawn functions were given.
    struct Spawned
    {
        int begun = 0, finished = 0;
        unsigned char collision = 0, scale = 0, finishScale = 0;
        double begin[12]{}, finish[12]{};
        unsigned char autoAtFinish = 0;
        float lifeAtFinish = 0;
        const void* context = nullptr;
    };
    static Spawned g_spawn;
    static std::wstring g_lastName;
    static double g_last[6]{};
    static bool g_lastTeleport = false;

    static void enlist(FakeObject* o)
    {
        o->index = static_cast<int32_t>(g_objs.size());
        g_objs.push_back(o);
        g_serials.push_back(1);
    }

    static FakeFunction* function(const wchar_t* name, uint16_t parms, std::initializer_list<FakeField> fields)
    {
        auto* f = new FakeFunction{};
        enlist(&f->base);
        f->name = name;
        f->base.name = g_nextName++;
        g_names[f->base.name] = name;
        f->parms = parms;
        FField** at = &f->first;
        for (const auto& x : fields)
        {
            auto* field = new FakeField(x);
            *at = reinterpret_cast<FField*>(field);
            at = &field->next;
        }
        return f;
    }

    // NewLocation, NewRotation, bSweep, SweepHitResult, bTeleport[, ReturnValue]
    static FakeFunction* locRot(const wchar_t* name, int32_t locSize)
    {
        return function(name, 0x140, {{nullptr, L"NewLocation", 0, locSize}, {nullptr, L"NewRotation", 0x18, 24},
                                      {nullptr, L"bSweep", 0x30, 1}, {nullptr, L"SweepHitResult", 0x38, 0x100},
                                      {nullptr, L"bTeleport", 0x138, 1}, {nullptr, L"ReturnValue", 0x139, 1}});
    }

    static FakeClass* make_class(std::initializer_list<FakeFunction*> fns, const wchar_t* cname = L"Bare", uint32_t name = 100,
                                 FakeClass* super = nullptr)
    {
        auto* c = new FakeClass{};
        enlist(&c->base);
        c->fns = fns;
        for (auto* f : fns) f->base.outer = &c->base;
        c->cname = cname;
        c->base.name = name;
        g_names[name] = cname;
        c->super = super;
        return c;
    }

    static FakeObject* make_object(const std::string& kind)
    {
        static FakeClass* actor = make_class({locRot(L"K2_SetActorLocationAndRotation", 24)}, L"Actor", 101);
        static FakeClass* comp = make_class({locRot(L"K2_SetRelativeLocationAndRotation", 24), locRot(L"K2_SetWorldLocationAndRotation", 24),
                                             function(L"K2_SetRelativeRotation", 0x128,
                                                      {{nullptr, L"NewRotation", 0, 24}, {nullptr, L"bSweep", 0x18, 1},
                                                       {nullptr, L"SweepHitResult", 0x20, 0x100}, {nullptr, L"bTeleport", 0x120, 1}})},
                                            L"Comp", 102);
        static FakeClass* subcomp = make_class({}, L"SubComp", 103, comp);
        static FakeClass* floaty = make_class({locRot(L"K2_SetActorLocationAndRotation", 12)});
        static FakeClass* bare = make_class({});
        // The game's two spawn functions, laid out as in Voyage's dump
        // (Engine.hpp, GameplayStatics); "old" without the scale method,
        // "bad" with a transform of floats.
        auto statics = [](const wchar_t* cname, uint32_t name, bool scale, int32_t transform) {
            return make_class({function(L"BeginDeferredActorSpawnFromClass", 0x90,
                                        scale ? std::initializer_list<FakeField>{{nullptr, L"WorldContextObject", 0, 8}, {nullptr, L"ActorClass", 8, 8},
                                                                                 {nullptr, L"SpawnTransform", 0x10, transform},
                                                                                 {nullptr, L"CollisionHandlingOverride", 0x70, 1}, {nullptr, L"Owner", 0x78, 8},
                                                                                 {nullptr, L"TransformScaleMethod", 0x80, 1}, {nullptr, L"ReturnValue", 0x88, 8}}
                                              : std::initializer_list<FakeField>{{nullptr, L"WorldContextObject", 0, 8}, {nullptr, L"ActorClass", 8, 8},
                                                                                 {nullptr, L"SpawnTransform", 0x10, transform},
                                                                                 {nullptr, L"CollisionHandlingOverride", 0x70, 1}, {nullptr, L"Owner", 0x78, 8},
                                                                                 {nullptr, L"ReturnValue", 0x88, 8}}),
                               function(L"FinishSpawningActor", 0x80,
                                        scale ? std::initializer_list<FakeField>{{nullptr, L"Actor", 0, 8}, {nullptr, L"SpawnTransform", 0x10, transform},
                                                                                 {nullptr, L"TransformScaleMethod", 0x70, 1}, {nullptr, L"ReturnValue", 0x78, 8}}
                                              : std::initializer_list<FakeField>{{nullptr, L"Actor", 0, 8}, {nullptr, L"SpawnTransform", 0x10, transform},
                                                                                 {nullptr, L"ReturnValue", 0x78, 8}})},
                              cname, name);
        };
        static FakeClass* staticsNow = statics(L"GameplayStatics", 110, true, 0x60);
        static FakeClass* staticsOld = statics(L"GameplayStaticsOld", 111, false, 0x60);
        static FakeClass* staticsBad = statics(L"GameplayStaticsBad", 112, true, 0x30);
        static FakeClass* pawn = [] {
            auto* c = make_class({function(L"ReceiveTick", 8, {}), function(L"ExecuteUbergraph", 8, {}),
                                  function(L"OnThingDestroyed", 16, {{nullptr, L"Actor", 0, 8}, {nullptr, L"Why", 8, 4}}),
                                  function(L"OnNumber", 8, {{nullptr, L"Count", 0, 4}}),
                                  // (const int& A, word W, int& Out) -> word, and a local of the script
                                  function(L"Mix", 0x30, {{nullptr, L"A", 0, 4, 1, 0x80 | 0x100 | 0x2}, {nullptr, L"W", 8, 16, 1, 0x80, nullptr, true},
                                                          {nullptr, L"Out", 0x18, 4, 1, 0x80 | 0x100}, {nullptr, L"ReturnValue", 0x20, 16, 1, 0x580, nullptr, true},
                                                          {nullptr, L"Local", 0x100, 4}})},
                                 L"Pawn", 120, actor);
            c->props = {new FakeField{nullptr, L"AutoPossessAI", AUTO_POSSESS, 1}, new FakeField{nullptr, L"InitialLifeSpan", LIFE_SPAN, 4},
                        new FakeField{nullptr, L"Wide", 0x80, 8}};
            constexpr uint64_t saved = 0x1000000;
            static FakeClass* box = make_class({}, L"Box", 130);
            box->first = reinterpret_cast<FField*>(new FakeField{reinterpret_cast<FField*>(new FakeField{nullptr, L"Word", 8, 16, 1, 0, nullptr, true}), L"Inner", 4, 4});
            c->props.push_back(new FakeField{nullptr, L"Box", 0xB0, 0x18, 1, 0, box});
            c->props.push_back(new FakeField{nullptr, L"Number", 0x90, 4, 1, saved});
            c->props.push_back(new FakeField{nullptr, L"Pair", 0x98, 4, 2, saved});
            c->props.push_back(new FakeField{nullptr, L"Timer", 0xA0, 4, 1, saved});
            actor->props.push_back(new FakeField{nullptr, L"SavedByActor", 0xA8, 4, 1, saved});
            for (auto* k : {c, actor})
                for (size_t i = k->props.size(); i-- > 0;)
                {
                    k->props[i]->next = k->first;
                    k->first = reinterpret_cast<FField*>(k->props[i]);
                }
            return c;
        }();
        static FakeClass* ghost = make_class({}, L"Ghost", 121, actor); // the game makes none of it
        if (kind == "pawn" || kind == "ghost")
        {
            auto* a = new FakeActor{};
            enlist(&a->base);
            a->base.cls = reinterpret_cast<UClass*>(kind == "pawn" ? pawn : ghost);
            const float life = 60.0f;
            std::memcpy(reinterpret_cast<unsigned char*>(a) + LIFE_SPAN, &life, 4);
            reinterpret_cast<unsigned char*>(a)[AUTO_POSSESS] = 3;
            return &a->base;
        }
        auto* o = new FakeObject{};
        enlist(o);
        if (kind == "statics" || kind == "statics_old" || kind == "statics_bad")
        {
            o->cls = reinterpret_cast<UClass*>(kind == "statics" ? staticsNow : kind == "statics_old" ? staticsOld : staticsBad);
            return o;
        }
        FakeClass* c = kind == "actor" ? actor : kind == "comp" || kind == "cdo" ? comp : kind == "subcomp" ? subcomp
                     : kind == "floaty" ? floaty : bare;
        o->cls = reinterpret_cast<UClass*>(c);
        if (kind == "cdo") o->flags = 0x10;
        if (kind == "sub") g_named.emplace_back(L"VoyagePersistentSubsystem", o);
        return o;
    }

    auto UObjectBase::GetClassPrivate() -> UClass*& { return reinterpret_cast<FakeObject*>(this)->cls; }
    auto UObjectBase::GetNamePrivate() -> FName& { return reinterpret_cast<FName&>(reinterpret_cast<FakeObject*>(this)->name); }
    auto UObjectBase::GetObjectFlags() -> EObjectFlags& { return reinterpret_cast<EObjectFlags&>(reinterpret_cast<FakeObject*>(this)->flags); }
    auto UObject::HasAnyInternalFlags(EInternalObjectFlags flags) -> bool { return (reinterpret_cast<FakeObject*>(this)->internal & flags) != 0; }
    auto UStruct::GetSuperStruct() -> UStruct*& { return reinterpret_cast<UStruct*&>(reinterpret_cast<FakeClass*>(this)->super); }
    auto UObject::GetFunctionByNameInChain(const wchar_t* name) -> UFunction*
    {
        auto* c = reinterpret_cast<FakeClass*>(reinterpret_cast<FakeObject*>(this)->cls);
        for (auto* f : c->fns)
            if (f->name == name) return reinterpret_cast<UFunction*>(f);
        return nullptr;
    }
    auto UObjectBase::GetOuterPrivate() -> UObject*& { return reinterpret_cast<UObject*&>(reinterpret_cast<FakeObject*>(this)->outer); }
    auto FName::ToString() -> std::wstring
    {
        const uint32_t index = *reinterpret_cast<const uint32_t*>(this);
        const auto it = g_names.find(index);
        return it == g_names.end() ? L"N" + std::to_wstring(index) : it->second;
    }
    auto UObject::GetPropertyByNameInChain(const wchar_t* name) -> FProperty*
    {
        for (auto* c = reinterpret_cast<FakeClass*>(reinterpret_cast<FakeObject*>(this)->cls); c; c = c->super)
            for (auto* p : c->props)
                if (p->name == name) return reinterpret_cast<FProperty*>(p);
        return nullptr;
    }
    auto FFrame::Node() -> UFunction*& { return reinterpret_cast<FakeFrame*>(this)->node; }
    auto FFrame::Code() -> uint8_t*& { return reinterpret_cast<FakeFrame*>(this)->code; }
    auto FFrame::Locals() -> uint8_t*& { return reinterpret_cast<FakeFrame*>(this)->locals; }
    auto FFrame::Object() -> UObject*& { return reinterpret_cast<FakeFrame*>(this)->object; }
    auto UFunction::RegisterPreHook(const UnrealScriptFunctionCallable& f, void*) -> int32_t
    {
        g_fnHooks[g_nextFnHook] = {this, f};
        return g_nextFnHook++;
    }
    auto UFunction::RegisterPostHook(const UnrealScriptFunctionCallable& f, void*) -> int32_t
    {
        g_fnPost[g_nextFnHook] = {this, f};
        return g_nextFnHook++;
    }
    auto UFunction::UnregisterHook(int32_t id) -> bool { return g_fnHooks.erase(id) + g_fnPost.erase(id) > 0; }
    auto FUObjectHashTables::StaticFindObjectByPath(UClass*, const wchar_t* path, bool, bool hashed) -> UObject*
    {
        ++g_pathFinds;
        if (!hashed) throw std::runtime_error("asked for the slow walk");
        const auto it = g_paths.find(path);
        if (it == g_paths.end() || g_serials[static_cast<size_t>(it->second->index)] <= 0) return nullptr;
        return reinterpret_cast<UObject*>(it->second);
    }
    auto UObject::ProcessEvent(UFunction* function, void* params) -> void
    {
        auto* f = reinterpret_cast<FakeFunction*>(function);
        if (f->name == L"BeginDeferredActorSpawnFromClass" || f->name == L"FinishSpawningActor")
        {
            auto* p = static_cast<unsigned char*>(params);
            const bool begin = f->name[0] == L'B';
            for (auto* x = reinterpret_cast<FakeField*>(f->first); x; x = reinterpret_cast<FakeField*>(x->next))
            {
                if (x->name == L"SpawnTransform") std::memcpy(begin ? g_spawn.begin : g_spawn.finish, p + x->offset, 0x60);
                if (x->name == L"CollisionHandlingOverride") g_spawn.collision = p[x->offset];
                if (x->name == L"TransformScaleMethod") (begin ? g_spawn.scale : g_spawn.finishScale) = p[x->offset];
                if (x->name == L"WorldContextObject") std::memcpy(&g_spawn.context, p + x->offset, 8);
            }
            if (begin)
            {
                ++g_spawn.begun;
                FakeClass* cls = nullptr;
                std::memcpy(&cls, p + 8, 8);
                FakeObject* made = cls->cname == L"Pawn" ? make_object("pawn") : nullptr;
                std::memcpy(p + 0x88, &made, 8);
            }
            else
            {
                ++g_spawn.finished;
                unsigned char* actor = nullptr;
                std::memcpy(&actor, p, 8);
                g_spawn.autoAtFinish = actor[AUTO_POSSESS];
                std::memcpy(&g_spawn.lifeAtFinish, actor + LIFE_SPAN, 4);
            }
            return;
        }
        ++g_calls;
        g_lastName = f->name;
        if (f->name == L"Mix")
        {
            auto* m = static_cast<unsigned char*>(params);
            int32_t a = 0;
            std::memcpy(&a, m, 4);
            ++a;
            std::memcpy(m + 0x18, &a, 4);
            std::memcpy(m + 0x20, m + 8, 16);
            return;
        }
        const auto* p = static_cast<const unsigned char*>(params);
        for (auto* x = reinterpret_cast<FakeField*>(f->first); x; x = reinterpret_cast<FakeField*>(x->next))
        {
            if (x->name == L"NewLocation") std::memcpy(g_last, p + x->offset, 24);
            if (x->name == L"NewRotation") std::memcpy(g_last + 3, p + x->offset, 24);
            if (x->name == L"bTeleport") g_lastTeleport = p[x->offset] != 0;
        }
    }
    auto FField::GetName() -> std::wstring { return reinterpret_cast<FakeField*>(this)->name; }
    auto FField::GetNext() -> FField*& { return reinterpret_cast<FakeField*>(this)->next; }
    auto FProperty::GetOffset_Internal() -> int32_t& { return reinterpret_cast<FakeField*>(this)->offset; }
    auto FProperty::GetElementSize() -> int32_t& { return reinterpret_cast<FakeField*>(this)->size; }
    static int g_values = 0; // values made and not yet destroyed
    // The kind of a field: the field itself stands for its class here.
    auto FField::GetClassPrivate() -> FFieldClass*&
    {
        static FFieldClass* c;
        c = reinterpret_cast<FFieldClass*>(this);
        return c;
    }
    auto FFieldClass::GetCastFlags() const -> uint64_t { return reinterpret_cast<const FakeField*>(this)->st ? 0x100000 : 0x8000; }
    auto FStructProperty::GetStruct() -> TObjectPtr<UScriptStruct>&
    {
        return reinterpret_cast<TObjectPtr<UScriptStruct>&>(reinterpret_cast<FakeField*>(this)->st);
    }
    // Numbers as digits, words as they are; anything else is not taken, with a
    // word to the device the caller gave (its second function, as the engine).
    auto FProperty::ExportTextItem_Direct(FString& out, const void* value, const void*, UObject*, int32_t, UObject*) const -> void
    {
        const auto* f = reinterpret_cast<const FakeField*>(this);
        int32_t n = 0;
        std::memcpy(&n, value, 4);
        const std::wstring s = f->word ? std::wstring(static_cast<const wchar_t*>(value)) : std::to_wstring(n);
        out.num = out.max = static_cast<int32_t>(s.size()) + 1;
        out.data = static_cast<wchar_t*>(std::malloc(static_cast<size_t>(out.num) * 2));
        std::memcpy(out.data, s.c_str(), static_cast<size_t>(out.num) * 2);
    }
    auto FProperty::ImportText_Direct(const wchar_t* text, void* value, UObject*, int32_t, FOutputDevice* errors) const -> const wchar_t*
    {
        const auto* f = reinterpret_cast<const FakeField*>(this);
        if (f->word)
        {
            const size_t n = std::wcslen(text);
            std::memcpy(value, text, (n + 1) * 2);
            return text + n;
        }
        wchar_t* end = nullptr;
        const long n = std::wcstol(text, &end, 10);
        if (end == text)
        {
            using Say = void (*)(void*, const wchar_t*, int, const void*);
            (*reinterpret_cast<Say**>(errors))[1](errors, L"no number", 2, nullptr);
            return nullptr;
        }
        const auto v = static_cast<int32_t>(n);
        std::memcpy(value, &v, 4);
        return end;
    }
    auto FProperty::GetArrayDim() -> int32_t& { return reinterpret_cast<FakeField*>(this)->dim; }
    auto FProperty::HasAnyPropertyFlags(uint64_t flags) const -> bool { return (reinterpret_cast<const FakeField*>(this)->flags & flags) != 0; }
    // One element, as the engine's Identical; the array is the caller's to walk.
    auto FProperty::Identical(const void* a, const void* b, uint32_t) -> bool
    {
        return std::memcmp(a, b, static_cast<size_t>(reinterpret_cast<FakeField*>(this)->size)) == 0;
    }
    auto FProperty::InitializeValue(void*) const -> void { ++g_values; }
    auto FProperty::DestroyValue(void*) const -> void { --g_values; }
    auto FProperty::CopyCompleteValue(void* dest, const void* src) const -> void
    {
        const auto* f = reinterpret_cast<const FakeField*>(this);
        std::memcpy(dest, src, static_cast<size_t>(f->size * f->dim));
    }
    auto UStruct::GetChildProperties() -> FField*& { return reinterpret_cast<FakeFunction*>(this)->first; }
    auto UFunction::GetParmsSize() -> uint16_t& { return reinterpret_cast<FakeFunction*>(this)->parms; }
    // persist.hpp: no save structs here (StaticFindObjectByPath finds none),
    // so these only have to exist.
    auto UStruct::InitializeStruct(void* dest, int32_t) const -> void { (void)dest; }
    auto UStruct::DestroyStruct(void* dest, int32_t) const -> void { (void)dest; }
    auto UStruct::GetStructureSize() const -> int32_t { return 0; }
    auto FMemory::Malloc(size_t count, uint32_t) -> void* { return std::malloc(count); }
    auto FMemory::Free(void* original) -> void { std::free(original); }
    FWeakObjectPtr::FWeakObjectPtr(const UObject* object)
    {
        const auto* o = reinterpret_cast<const FakeObject*>(object);
        ObjectIndex = o->index;
        ObjectSerialNumber = g_serials[static_cast<size_t>(o->index)];
    }
    auto FWeakObjectPtr::Get() const -> UObject*
    {
        if (ObjectIndex < 0 || ObjectIndex >= static_cast<int32_t>(g_objs.size())) return nullptr;
        // A slot whose object is gone has no valid serial number (< 0 here).
        if (ObjectSerialNumber <= 0 || g_serials[static_cast<size_t>(ObjectIndex)] != ObjectSerialNumber) return nullptr;
        return reinterpret_cast<UObject*>(g_objs[static_cast<size_t>(ObjectIndex)]);
    }
    auto UObjectGlobals::FindFirstOf(const wchar_t* name) -> UObject*
    {
        ++g_finds;
        for (auto& [n, o] : g_named)
            if (n == name && g_serials[static_cast<size_t>(o->index)] > 0) return reinterpret_cast<UObject*>(o);
        return nullptr;
    }

    // New objects: the listeners the DLL put in, called as the engine does
    // (also from another thread, FakeCreate's third argument).
    static std::vector<FUObjectCreateListener*> g_listeners;
    static int32_t g_itemIndex[1 << 16];
    auto FUObjectArray::AddUObjectCreateListener(FUObjectCreateListener* l) -> void
    {
        for (auto* x : g_listeners)
            if (x == l) throw std::runtime_error("listener added twice");
        g_listeners.push_back(l);
    }
    auto FUObjectArray::RemoveUObjectCreateListener(FUObjectCreateListener* l) -> void
    {
        std::erase(g_listeners, l);
    }
    static std::vector<FUObjectDeleteListener*> g_dlisteners;
    auto FUObjectArray::AddUObjectDeleteListener(FUObjectDeleteListener* l) -> void
    {
        for (auto* x : g_dlisteners)
            if (x == l) throw std::runtime_error("listener added twice");
        g_dlisteners.push_back(l);
    }
    auto FUObjectArray::RemoveUObjectDeleteListener(FUObjectDeleteListener* l) -> void
    {
        std::erase(g_dlisteners, l);
    }
    static int g_findObjects = 0;
    auto UObjectGlobals::FindObjects(size_t, const wchar_t* cls, const wchar_t*, std::vector<UObject*>& out, int32_t, int32_t banned,
                                     bool) -> void
    {
        ++g_findObjects;
        for (auto* o : g_objs)
        {
            if (!o->cls || g_serials[static_cast<size_t>(o->index)] <= 0 || (static_cast<int32_t>(o->flags) & banned)) continue;
            for (auto* c = reinterpret_cast<FakeClass*>(o->cls); c; c = c->super)
                if (c->cname == cls)
                {
                    out.push_back(reinterpret_cast<UObject*>(o));
                    break;
                }
        }
    }
    auto FUObjectArray::IndexToObject(int32_t index) -> FUObjectItem*
    {
        if (index < 0 || index >= static_cast<int32_t>(g_objs.size())) return nullptr;
        g_itemIndex[index] = index;
        return reinterpret_cast<FUObjectItem*>(&g_itemIndex[index]);
    }
    auto FUObjectItem::GetUObject() const -> UObject*
    {
        const int32_t i = *reinterpret_cast<const int32_t*>(this);
        return g_serials[static_cast<size_t>(i)] > 0 ? reinterpret_cast<UObject*>(g_objs[static_cast<size_t>(i)]) : nullptr;
    }
    auto FUObjectItem::IsUnreachable() const -> bool { return false; }
    auto FUObjectItem::IsPendingKill() const -> bool
    {
        return g_serials[static_cast<size_t>(*reinterpret_cast<const int32_t*>(this))] <= 0;
    }

    // UE4SS' hooks: the callbacks kept by id, called by the test as the game
    // would (FakeCall, FakeEndPlay).
    namespace Hook
    {
        FCallbackOptions::FCallbackOptions() { std::memset(room, 0x5A, sizeof room); }
        FCallbackOptions::FCallbackOptions(const FCallbackOptions& o) { std::memcpy(room, o.room, sizeof room); }
        FCallbackOptions::~FCallbackOptions() = default;

        static uint64_t g_nextId = 1;
        static std::map<uint64_t, ProcessEventCallback> g_pePre, g_pePost;
        static std::map<uint64_t, ScriptCallback> g_scriptPre, g_scriptPost;
        static std::map<uint64_t, EndPlayCallback> g_endPre;
        static bool room_ok(const FCallbackOptions& o) { return o.room[0] == 0x5A && o.room[sizeof o.room - 1] == 0x5A; }
        template <typename M, typename F>
        static uint64_t keep(M& m, F f, const FCallbackOptions& o)
        {
            if (!room_ok(o)) throw std::runtime_error("options not made by their constructor");
            m[g_nextId] = std::move(f);
            return g_nextId++;
        }
        auto RegisterProcessEventPreCallback(ProcessEventCallback f, FCallbackOptions o) -> uint64_t { return keep(g_pePre, std::move(f), o); }
        auto RegisterProcessEventPostCallback(ProcessEventCallback f, FCallbackOptions o) -> uint64_t { return keep(g_pePost, std::move(f), o); }
        auto RegisterProcessLocalScriptFunctionPreCallback(ScriptCallback f, FCallbackOptions o) -> uint64_t { return keep(g_scriptPre, std::move(f), o); }
        auto RegisterProcessLocalScriptFunctionPostCallback(ScriptCallback f, FCallbackOptions o) -> uint64_t { return keep(g_scriptPost, std::move(f), o); }
        auto RegisterEndPlayPreCallback(EndPlayCallback f, FCallbackOptions o) -> uint64_t { return keep(g_endPre, std::move(f), o); }
        auto UnregisterCallback(uint64_t id) -> bool
        {
            return g_pePre.erase(id) + g_pePost.erase(id) + g_scriptPre.erase(id) + g_scriptPost.erase(id) + g_endPre.erase(id) > 0;
        }
        static size_t count() { return g_pePre.size() + g_pePost.size() + g_scriptPre.size() + g_scriptPost.size() + g_endPre.size() + g_fnHooks.size() + g_fnPost.size(); }
        static TCallbackIterationData<void>& data()
        {
            static char room[64];
            return *reinterpret_cast<TCallbackIterationData<void>*>(room);
        }
    } // namespace Hook
} // namespace RC::Unreal

namespace RC
{
    auto UE4SSRuntime::IsProcessEventAvailable() -> bool { return Unreal::g_processEvent; }
    auto UE4SSRuntime::IsFUObjectHashTablesAvailable() -> bool { return Unreal::g_hashTables; }
} // namespace RC

namespace RC::LuaType
{
    auto auto_construct_object(const LuaMadeSimple::Lua& lua, Unreal::UObject* object) -> void
    {
        lua.set_integer(reinterpret_cast<int64_t>(object));
    }
} // namespace RC::LuaType

using namespace RC;

static int fake_make(const Lua& lua)
{
    const auto kind = std::string(lua.get_string());
    lua.set_integer(reinterpret_cast<int64_t>(Unreal::make_object(kind)));
    return 1;
}

// FakePoke(object, property, value [, element]) writes an int32 into it (a
// pointer's 8 bytes into a field of 8).
static int fake_poke(const Lua& lua)
{
    auto* o = reinterpret_cast<unsigned char*>(lua.get_integer());
    const auto name8 = std::string(lua.get_string());
    const int64_t value = lua.get_integer();
    const int64_t element = lua.is_integer() ? lua.get_integer() : 0;
    const std::wstring name(name8.begin(), name8.end());
    auto* p = reinterpret_cast<Unreal::FakeField*>(reinterpret_cast<Unreal::UObject*>(o)->GetPropertyByNameInChain(name.c_str()));
    if (!p) throw std::runtime_error("no such property: " + name8);
    std::memcpy(o + p->offset + element * p->size, &value, p->size == 8 ? 8 : 4);
    return 0;
}
static int fake_values(const Lua& lua)
{
    lua.set_integer(Unreal::g_values);
    return 1;
}

// The object is gone: its slot gets a new serial number (and a "sub" is no
// longer found).
static int fake_kill(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    for (auto* l : Unreal::g_dlisteners) l->NotifyUObjectDeleted(reinterpret_cast<Unreal::UObjectBase*>(o), o->index);
    Unreal::g_serials[static_cast<size_t>(o->index)] = -Unreal::g_serials[static_cast<size_t>(o->index)] - 1;
    return 0;
}

// FakeCreate(kind, count, onThread): count new objects, each announced to the
// listeners; returns the last one and the address of its class.
static int fake_create(const Lua& lua)
{
    const auto kind = std::string(lua.get_string());
    const int64_t count = lua.get_integer();
    const bool onThread = lua.get_bool();
    Unreal::FakeObject* last = nullptr;
    auto make = [&] {
        for (int64_t i = 0; i < count; ++i)
        {
            last = Unreal::make_object(kind);
            for (auto* l : Unreal::g_listeners)
                l->NotifyUObjectCreated(reinterpret_cast<Unreal::UObjectBase*>(last), last->index);
        }
    };
    if (onThread) std::thread(make).join();
    else make();
    lua.set_integer(reinterpret_cast<int64_t>(last));
    lua.set_integer(reinterpret_cast<int64_t>(last->cls));
    return 2;
}

static int fake_listeners(const Lua& lua)
{
    lua.set_integer(static_cast<int64_t>(Unreal::g_listeners.size()));
    lua.set_integer(static_cast<int64_t>(Unreal::g_dlisteners.size()));
    lua.set_integer(Unreal::g_findObjects);
    return 3;
}

// FakeFlags(object, flags, internal or nothing): its EObjectFlags and EInternalObjectFlags.
static int fake_flags(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    o->flags = static_cast<uint32_t>(lua.get_integer());
    o->internal = lua.is_integer() ? static_cast<int32_t>(lua.get_integer()) : 0;
    return 0;
}

// FakeKillOn(object): the object is destroyed on another thread.
static int fake_kill_on(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    std::thread([o] {
        for (auto* l : Unreal::g_dlisteners) l->NotifyUObjectDeleted(reinterpret_cast<Unreal::UObjectBase*>(o), o->index);
    }).join();
    Unreal::g_serials[static_cast<size_t>(o->index)] = -Unreal::g_serials[static_cast<size_t>(o->index)] - 1;
    return 0;
}

static int fake_last(const Lua& lua)
{
    const std::string name(Unreal::g_lastName.begin(), Unreal::g_lastName.end());
    lua.set_string(name.data(), name.size());
    for (double v : Unreal::g_last) lua.set_number(v);
    lua.set_bool(Unreal::g_lastTeleport);
    lua.set_integer(Unreal::g_calls);
    lua.set_integer(Unreal::g_finds);
    return 10;
}

static Unreal::UFunction* fn_of(Unreal::FakeObject* o, const std::string& name)
{
    const std::wstring wide(name.begin(), name.end());
    for (auto* c = reinterpret_cast<Unreal::FakeClass*>(o->cls); c; c = c->super)
        for (auto* f : c->fns)
            if (f->name == wide) return reinterpret_cast<Unreal::UFunction*>(f);
    return nullptr;
}

// FakeFn(object, name) -> the address of the object's function
static int fake_fn(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    lua.set_integer(reinterpret_cast<int64_t>(fn_of(o, std::string(lua.get_string()))));
    return 1;
}

// FakeCall(object, function, script, ending, reason, inner): the game calls
// the function on the object, through ProcessEvent or (script) from script.
// ending: an actor that ends play inside the call, with that reason;
// inner: a function called from script inside the call before that.
static int fake_call(const Lua& lua)
{
    using namespace Unreal;
    auto* o = reinterpret_cast<FakeObject*>(lua.get_integer());
    UFunction* fn = fn_of(o, std::string(lua.get_string()));
    const bool script = lua.get_bool();
    auto* ending = reinterpret_cast<FakeObject*>(lua.is_integer() ? lua.get_integer() : 0);
    const int64_t reason = lua.is_integer() ? lua.get_integer() : 0;
    const std::string inner = lua.is_string() ? std::string(lua.get_string()) : std::string();
    FakeFrame frame{fn}, innerFrame{inner.empty() ? nullptr : fn_of(o, inner)};
    auto* obj = reinterpret_cast<UObject*>(o);
    if (script) for (auto& [id, f] : Hook::g_scriptPre) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
    else for (auto& [id, f] : Hook::g_pePre) f(Hook::data(), obj, fn, nullptr);
    if (innerFrame.node) for (auto& [id, f] : Hook::g_scriptPre) f(Hook::data(), obj, reinterpret_cast<FFrame&>(innerFrame), nullptr);
    if (ending)
        for (auto& [id, f] : Hook::g_endPre) f(Hook::data(), reinterpret_cast<AActor*>(ending), static_cast<EEndPlayReason>(reason | 0x7700));
    if (innerFrame.node) for (auto& [id, f] : Hook::g_scriptPost) f(Hook::data(), obj, reinterpret_cast<FFrame&>(innerFrame), nullptr);
    if (script) for (auto& [id, f] : Hook::g_scriptPost) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
    else for (auto& [id, f] : Hook::g_pePost) f(Hook::data(), obj, fn, nullptr);
    return 0;
}

// FakeCallArg(object, function, script, given): the function called with
// `given` (an object's address, or 0) as its first parameter.
static int fake_call_arg(const Lua& lua)
{
    using namespace Unreal;
    auto* o = reinterpret_cast<FakeObject*>(lua.get_integer());
    UFunction* fn = fn_of(o, std::string(lua.get_string()));
    const bool script = lua.get_bool();
    uint8_t parms[16]{};
    const int64_t given = lua.get_integer();
    std::memcpy(parms, &given, 8);
    FakeFrame frame{fn, nullptr, parms};
    auto* obj = reinterpret_cast<UObject*>(o);
    if (script)
    {
        for (auto& [id, f] : Hook::g_scriptPre) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
        for (auto& [id, f] : Hook::g_scriptPost) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
    }
    else
    {
        for (auto& [id, f] : Hook::g_pePre) f(Hook::data(), obj, fn, parms);
        for (auto& [id, f] : Hook::g_pePost) f(Hook::data(), obj, fn, parms);
    }
    return 0;
}

// FakeName(object, name, outer): the object's name and what it is in.
static int fake_name(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    const std::string name(lua.get_string());
    o->name = Unreal::g_nextName++;
    Unreal::g_names[o->name] = std::wstring(name.begin(), name.end());
    o->outer = reinterpret_cast<Unreal::FakeObject*>(lua.is_integer() ? lua.get_integer() : 0);
    return 0;
}

// FakeNamed(object, function, name, how): a native function given a name, as
// "event" (ProcessEvent), "const", "local" or "member" in a blueprint's
// script, or as "call" (the result of another call, which is not read).
static int fake_named(const Lua& lua)
{
    using namespace Unreal;
    auto* o = reinterpret_cast<FakeObject*>(lua.get_integer());
    const std::string fname = std::string(lua.get_string());
    UFunction* fn = fn_of(o, fname);
    const std::string text = std::string(lua.get_string()), how = std::string(lua.get_string());
    const uint32_t index = g_nextName++;
    g_names[index] = std::wstring(text.begin(), text.end());
    const uint32_t name[2]{index, 0};
    static FakeField var{nullptr, L"Var", 0x48, 8};
    uint8_t vars[0x80]{}, code[32]{};
    FakeFrame frame{how == "event" ? fn : fn_of(o, "ReceiveTick"), code, vars, reinterpret_cast<UObject*>(vars)};
    const FakeField* at = &var;
    if (how == "event") frame.code = nullptr, std::memcpy(vars, name, 8);
    else if (how == "const") code[0] = 0x21, std::memcpy(code + 1, &index, 4), std::memcpy(code + 5, &index, 4);
    else if (how == "call") code[0] = 0x1C;
    else code[0] = how == "local" ? 0x00 : 0x01, std::memcpy(code + 1, &at, 8), std::memcpy(vars + 0x48, name, 8);
    UnrealScriptFunctionCallableContext c{reinterpret_cast<UObject*>(o), reinterpret_cast<FFrame&>(frame), nullptr};
    for (auto& [id, h] : g_fnHooks)
        if (h.first == fn) h.second(c, nullptr);
    return 0;
}

// FakeNative(object, function, seen, at, end) -> the byte: the game calls the
// object's native function, whose body reads the byte `at` of `seen` (as
// FeedHuman reads its rack's bPaused). end false: the call's end is not told.
static int fake_native(const Lua& lua)
{
    using namespace Unreal;
    auto* o = reinterpret_cast<FakeObject*>(lua.get_integer());
    UFunction* fn = fn_of(o, std::string(lua.get_string()));
    auto* seen = reinterpret_cast<unsigned char*>(lua.get_integer());
    const int64_t at = lua.get_integer();
    const bool end = lua.is_bool() ? lua.get_bool() : true;
    FakeFrame frame{fn};
    UnrealScriptFunctionCallableContext c{reinterpret_cast<UObject*>(o), reinterpret_cast<FFrame&>(frame), nullptr};
    for (auto& [id, h] : g_fnHooks)
        if (h.first == fn) h.second(c, nullptr);
    const int64_t byte = seen[at];
    if (end)
        for (auto& [id, h] : g_fnPost)
            if (h.first == fn) h.second(c, nullptr);
    lua.set_integer(byte);
    return 1;
}

// FakeEndPlay(actor, reason, onThread): outside any call.
static int fake_end_play(const Lua& lua)
{
    using namespace Unreal;
    auto* a = reinterpret_cast<AActor*>(lua.get_integer());
    const int64_t reason = lua.get_integer();
    const bool onThread = lua.get_bool();
    auto run = [&] { for (auto& [id, f] : Hook::g_endPre) f(Hook::data(), a, static_cast<EEndPlayReason>(reason)); };
    if (onThread) std::thread(run).join();
    else run();
    return 0;
}

// FakeBench(object, function, count, script) -> nanoseconds per call (before and after)
static int fake_bench(const Lua& lua)
{
    using namespace Unreal;
    auto* o = reinterpret_cast<FakeObject*>(lua.get_integer());
    UFunction* fn = fn_of(o, std::string(lua.get_string()));
    const int64_t count = lua.get_integer();
    const bool script = lua.get_bool();
    FakeFrame frame{fn};
    auto* obj = reinterpret_cast<UObject*>(o);
    const auto t0 = std::chrono::steady_clock::now();
    for (int64_t i = 0; i < count; ++i)
    {
        if (script)
        {
            for (auto& [id, f] : Hook::g_scriptPre) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
            for (auto& [id, f] : Hook::g_scriptPost) f(Hook::data(), obj, reinterpret_cast<FFrame&>(frame), nullptr);
        }
        else
        {
            for (auto& [id, f] : Hook::g_pePre) f(Hook::data(), obj, fn, nullptr);
            for (auto& [id, f] : Hook::g_pePost) f(Hook::data(), obj, fn, nullptr);
        }
    }
    const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - t0).count();
    lua.set_number(static_cast<double>(ns) / static_cast<double>(count));
    return 1;
}

// FakeHooks([processEvent]) -> callbacks in UE4SS now; sets whether UE4SS has ProcessEvent
static int fake_hooks(const Lua& lua)
{
    if (lua.is_bool()) Unreal::g_processEvent = lua.get_bool();
    lua.set_integer(static_cast<int64_t>(Unreal::Hook::count()));
    return 1;
}

// FakePath(object, path): the object is found at that path. FakeTables(on, [reset]) -> lookups so far
static int fake_path(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    const auto p = std::string(lua.get_string());
    Unreal::g_paths[std::wstring(p.begin(), p.end())] = o;
    return 0;
}
static int fake_tables(const Lua& lua)
{
    Unreal::g_hashTables = lua.get_bool();
    lua.set_integer(Unreal::g_pathFinds);
    return 1;
}

// FakeClassOf(object) -> the address of its class
static int fake_class_of(const Lua& lua)
{
    auto* o = reinterpret_cast<Unreal::FakeObject*>(lua.get_integer());
    lua.set_integer(reinterpret_cast<int64_t>(o->cls));
    return 1;
}

// FakeSpawned() -> begun, finished, collision, scale, finish scale, x, y, z,
//                  qx, qy, qz, qw, scale x, auto possess and life span at finish, context
static int fake_spawned(const Lua& lua)
{
    const auto& g = Unreal::g_spawn;
    lua.set_integer(g.begun);
    lua.set_integer(g.finished);
    lua.set_integer(g.collision);
    lua.set_integer(g.scale);
    lua.set_integer(g.finishScale);
    for (int i = 4; i < 7; ++i) lua.set_number(g.finish[i]);
    for (int i = 0; i < 4; ++i) lua.set_number(g.begin[i]);
    lua.set_number(g.begin[8]);
    lua.set_integer(g.autoAtFinish);
    lua.set_number(g.lifeAtFinish);
    lua.set_integer(reinterpret_cast<int64_t>(g.context));
    return 16;
}

// FakeRead(object, offset, size) -> the byte or the float there
static int fake_read(const Lua& lua)
{
    auto* o = reinterpret_cast<unsigned char*>(lua.get_integer());
    const int64_t at = lua.get_integer(), size = lua.get_integer();
    if (size == 1) lua.set_integer(o[at]);
    else
    {
        float f;
        std::memcpy(&f, o + at, 4);
        lua.set_number(f);
    }
    return 1;
}

static int sleep_ms(const Lua& lua)
{
    Sleep(static_cast<DWORD>(lua.get_integer()));
    return 0;
}

// What run_host started, for FakeReinstall.
static const wchar_t* g_dll{};
static CppUserModBase* g_mod{};
static Lua *g_lua{}, *g_main{}, *g_async{}, *g_hook{};

static bool still_loaded() { return GetModuleHandleW(g_dll) != nullptr; }

// FakeReinstall(again) -> is the DLL still there: the mod uninstalled and its DLL let
// go, as "Reinstall" in UE4SS' mod list does (CppMod.cpp, ~CppMod), while Lua keeps
// its functions. again: loaded and started once more, as after it.
static int fake_reinstall(const Lua& lua)
{
    const bool again = lua.get_bool();
    const auto old = GetModuleHandleW(g_dll);
    reinterpret_cast<void (*)(CppUserModBase*)>(GetProcAddress(old, "uninstall_mod"))(g_mod);
    g_mod = nullptr;
    FreeLibrary(old);
    const bool there = still_loaded();
    if (again)
    {
        const auto module = LoadLibraryExW(g_dll, nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
        g_mod = reinterpret_cast<CppUserModBase* (*)()>(GetProcAddress(module, "start_mod"))();
        g_mod->on_lua_start(L"CoopSync", *g_lua, *g_main, *g_async, g_hook);
    }
    lua.set_bool(there);
    return 1;
}

// FakeSea() -> the float of the host's r.Water.OverrideWavesTime (host.cpp)
static int fake_sea(const Lua& lua)
{
    lua.set_number(*reinterpret_cast<volatile float*>(GetProcAddress(GetModuleHandleW(nullptr), "g_sea")));
    return 1;
}

// FakeUpdate(): UE4SS' update of the mod
static int fake_update(const Lua&)
{
    g_mod->on_update();
    return 0;
}

extern "C" __declspec(dllexport) int run_host(const wchar_t* dll, const char* script)
{
    g_dll = dll;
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
        g_mod = mod, g_lua = &lua, g_main = &main, g_async = &async, g_hook = &hook;
        main.register_function("FakeReinstall", &fake_reinstall);
        main.register_function("Sleep", &sleep_ms);
        main.register_function("FakeMake", &fake_make);
        main.register_function("FakePoke", &fake_poke);
        main.register_function("FakeValues", &fake_values);
        main.register_function("FakeKill", &fake_kill);
        main.register_function("FakeLast", &fake_last);
        main.register_function("FakeCreate", &fake_create);
        main.register_function("FakeListeners", &fake_listeners);
        main.register_function("FakeKillOn", &fake_kill_on);
        main.register_function("FakeFlags", &fake_flags);
        main.register_function("FakeFn", &fake_fn);
        main.register_function("FakeCall", &fake_call);
        main.register_function("FakeCallArg", &fake_call_arg);
        main.register_function("FakeName", &fake_name);
        main.register_function("FakeEndPlay", &fake_end_play);
        main.register_function("FakeNative", &fake_native);
        main.register_function("FakeBench", &fake_bench);
        main.register_function("FakeHooks", &fake_hooks);
        main.register_function("FakeNamed", &fake_named);
        main.register_function("FakePath", &fake_path);
        main.register_function("FakeTables", &fake_tables);
        main.register_function("FakeClassOf", &fake_class_of);
        main.register_function("FakeSpawned", &fake_spawned);
        main.register_function("FakeRead", &fake_read);
        main.register_function("FakeSea", &fake_sea);
        main.register_function("FakeUpdate", &fake_update);
        mod->on_update();
        mod->on_unreal_init();
        mod->on_lua_start(L"SomeOtherMod", lua, main, async, &hook);
        if (lua_getglobal(lua.get_lua_state(), "CoopNativeSend") != LUA_TNIL) throw std::runtime_error("registered for a foreign mod");
        lua_pop(lua.get_lua_state(), 1);
        std::vector<Lua*> hooks{&hook};
        mod->on_lua_start(L"CoopSync", lua, main, async, &hook);
        mod->on_lua_start(L"CoopSync", lua, main, async, hooks);
        mod->on_lua_start(lua, main, async, &hook);
        mod->on_cpp_mods_loaded();
        hook.execute_string("assert(CoopNativeTime() > 0)"); // hooks have a state of their own
        main.execute_file(script);
        if (g_mod) g_mod->on_lua_stop(L"CoopSync", lua, main, async, &hook);
    }
    catch (std::exception& e)
    {
        std::printf("%s\n", e.what());
        result = 1;
    }
    // The engine at quitting (UObjectArray.cpp, ShutdownUObjectArray): every
    // listener is told, last first, and none may be left after that.
    for (auto i = static_cast<int>(Unreal::g_listeners.size()) - 1; i >= 0; --i)
        if (i < static_cast<int>(Unreal::g_listeners.size())) Unreal::g_listeners[static_cast<size_t>(i)]->OnUObjectArrayShutdown();
    for (auto i = static_cast<int>(Unreal::g_dlisteners.size()) - 1; i >= 0; --i)
        if (i < static_cast<int>(Unreal::g_dlisteners.size())) Unreal::g_dlisteners[static_cast<size_t>(i)]->OnUObjectArrayShutdown();
    if (!Unreal::g_listeners.empty() || !Unreal::g_dlisteners.empty())
        result = std::printf("a listener stayed in the engine's list after the object array shut down (fatal in the game)\n"), 1;
    if (g_mod) stop(g_mod);
    if (!Unreal::g_listeners.empty() || !Unreal::g_dlisteners.empty()) result = std::printf("a listener stayed after the mod was stopped\n"), 1;
    if (g_mod) FreeLibrary(module);
    // Its hooks may stay, for its code does too (main.cpp, stay_loaded).
    if (!still_loaded()) result = std::printf("the DLL went, and Lua still holds its functions\n"), 1;
    return result;
}
