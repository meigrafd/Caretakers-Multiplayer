// savedump.hpp on a save laid out by hand the way UE 5.8 lays out
// UVoyageSaveGame (docs/guest-inventory-in-save.md): one progress, two levels,
// the character with three component blobs, a lamp owned by the character, an
// actor of the world. Then a map whose counts are wrong, and holes in the maps.
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "../src/savedump.hpp"

using namespace savedump;

namespace
{
    int failures = 0;

    void expect(bool ok, const char* what, const std::string& out)
    {
        if (ok) return;
        ++failures;
        std::printf("FAIL %s\n%s\n", what, out.c_str());
    }

    bool has(const std::string& out, const char* part) { return out.find(part) != std::string::npos; }

    // Owns the memory of everything made here.
    std::vector<std::vector<uint8_t>> keep;

    uint8_t* block(size_t bytes)
    {
        keep.emplace_back(bytes, uint8_t{0});
        return keep.back().data();
    }

    template <class T>
    void put(uint8_t* p, const T& v) { std::memcpy(p, &v, sizeof(T)); }

    TArrayRaw array(const void* data, int32_t num) { return {static_cast<const uint8_t*>(data), num, num}; }

    TArrayRaw fstring(const wchar_t* s)
    {
        const auto n = static_cast<int32_t>(std::wcslen(s) + 1);
        auto* mem = block(static_cast<size_t>(n) * sizeof(wchar_t));
        std::memcpy(mem, s, static_cast<size_t>(n) * sizeof(wchar_t));
        return array(mem, n);
    }

    // A set of n elements of the stride; holes: indices not in use.
    TSetRaw set(uint8_t* elements, int32_t n, std::vector<int> holes = {})
    {
        TSetRaw s{};
        s.elements = array(elements, n);
        s.numBits = s.maxBits = n;
        for (int32_t i = 0; i < n; ++i) s.inlineBits[i >> 5] |= 1u << (i & 31);
        for (const int h : holes) s.inlineBits[h >> 5] &= ~(1u << (h & 31));
        s.numFree = static_cast<int32_t>(holes.size());
        s.firstFree = holes.empty() ? -1 : holes[0];
        return s;
    }

    uint8_t* actor(uint8_t* element, uint64_t id, const wchar_t* owner, std::vector<std::pair<uint32_t, int32_t>> comps,
                   int32_t ownBytes)
    {
        uint8_t* a = element + 8;
        put(element, id);
        put(a + ACTOR_ID, id);
        if (owner) put(a + ACTOR_OWNER + 8 + 16, fstring(owner));
        auto* ce = block(COMPONENT_STRIDE * comps.size() + 8);
        for (size_t i = 0; i < comps.size(); ++i)
        {
            uint8_t* e = ce + i * COMPONENT_STRIDE;
            put(e, comps[i].first);
            put(e + 8, array(block(static_cast<size_t>(comps[i].second) + 1), comps[i].second));
        }
        put(a + ACTOR_COMPONENTS, set(ce, static_cast<int32_t>(comps.size())));
        put(a + ACTOR_BYTES, array(block(static_cast<size_t>(ownBytes) + 1), ownBytes));
        return a;
    }

    uint8_t* save_with(bool hole)
    {
        auto* level1 = block(ACTOR_STRIDE * 3);
        actor(level1, 42, nullptr, {{0x1111, 300}, {0x2222, 4000}, {0x3333, 0}}, 64);
        actor(level1 + ACTOR_STRIDE, 7, L"PersistentLevel.BP_FirstPersonCharacter_New_C_0", {{0x4444, 156}}, 8);
        actor(level1 + 2 * ACTOR_STRIDE, 9, L"PersistentLevel.SomethingElse", {}, 0);
        auto* level2 = block(ACTOR_STRIDE * 2);
        actor(level2, 5, nullptr, {}, 0);
        actor(level2 + ACTOR_STRIDE, 6, nullptr, {}, 0);

        auto* levels = block(LEVEL_STRIDE * 2);
        put(levels + 8, set(level1, 3));
        put(levels + LEVEL_STRIDE + 8, set(level2, 2, hole ? std::vector<int>{0} : std::vector<int>{}));

        auto* progress = block(PROGRESS_STRIDE);
        put(progress, fstring(L"Main"));
        uint8_t* gp = progress + 16;
        put(gp + PROGRESS_ACTORS, set(levels, 2));
        auto* bar = block(0xA0 * 3);
        put(gp + PROGRESS_ACTION_BAR, set(bar, 3, {1}));

        auto* save = block(0x100);
        put(save + SAVE_GAME_PROGRESS, set(progress, 1));
        return save;
    }
} // namespace

int main()
{
    std::string out;
    dump(save_with(false), 42, out);
    expect(has(out, "progress 'Main': 2 levels, 5 actors, action bar 2, actor value at 8\n"), "counts", out);
    expect(has(out, "character 42 in level 1: components 00001111=300 00002222=4000 00003333=0; actor bytes 64"), "character", out);
    expect(has(out, "on the character: 7 owner PersistentLevel.BP_FirstPersonCharacter_New_C_0: components 00004444=156"), "owned", out);
    expect(!has(out, "SomethingElse"), "not owned", out);
    expect(has(out, "  subsystems:\n"), "no subsystems", out);
    expect(has(out, "  big 42 in {n:0:0} class  name {n:0:0} owner '' total 4364:"), "largest record first", out);
    expect(has(out, "  big 7 in"), "second largest", out);

    out.clear();
    dump(save_with(true), 42, out);
    expect(has(out, "2 levels, 4 actors"), "a hole is skipped", out);

    out.clear();
    dump(save_with(false), 99, out);
    expect(has(out, "character not found"), "missing character", out);

    auto* bad = block(0x100);
    TSetRaw wrong{};
    wrong.elements = {nullptr, 5, 5};
    wrong.numBits = 5;
    put(bad + SAVE_GAME_PROGRESS, wrong);
    out.clear();
    dump(bad, 42, out);
    expect(has(out, "GameProgress looks wrong"), "null data with a count", out);

    wrong.elements = {bad, 300, 300};
    wrong.numBits = wrong.maxBits = 300;
    put(bad + SAVE_GAME_PROGRESS, wrong);
    out.clear();
    dump(bad, 42, out);
    expect(has(out, "GameProgress looks wrong"), "more bits than inline without heap words", out);

    // Class counts and the records of one class (the fake classes are null).
    out.clear();
    classes(save_with(false), out);
    expect(has(out, "{n:0:0}=5"), "class counts", out);
    out.clear();
    records(save_with(false), {0u}, out);
    expect(has(out, "42 {n:") && has(out, " | bytes 4364") && has(out, "7 {n:"), "records of a class", out);
    out.clear();
    records(save_with(false), {1u}, out);
    expect(out.empty(), "no record of another class", out);

    out.clear();
    blobs(save_with(false), {uint64_t{7}}, out);
    expect(has(out, "blob 7 00004444 ") && has(out, "blob 7 own 0000000000000000\n") && !has(out, "blob 42"), "blobs of one record", out);

    // A record whose key is not its id: the level is skipped, not misread.
    auto* odd = save_with(false);
    {
        const auto progress = read<TSetRaw>(odd + SAVE_GAME_PROGRESS);
        const auto levels = read<TSetRaw>(progress.elements.data + 16 + PROGRESS_ACTORS);
        const auto list = read<TSetRaw>(levels.elements.data + 8);
        put(const_cast<uint8_t*>(list.elements.data), uint64_t{12345});
    }
    out.clear();
    dump(odd, 42, out);
    expect(has(out, "some levels skipped") && has(out, "character not found"), "key and id differ", out);

    std::printf(failures ? "savedump: %d failed\n" : "savedump: ok\n", failures);
    return failures ? 1 : 0;
}
