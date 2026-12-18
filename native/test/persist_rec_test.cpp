// persist_rec.hpp alone: where a save record keeps the thing's saved
// properties, in the tagged record the game writes since 2026-12-17 and in
// the older one with the properties last.
#include <cstdio>
#include <string>

#include "../src/persist_rec.hpp"

using namespace coopsync::persist;

namespace
{
    int failures = 0;

    void expect(bool ok, const char* what)
    {
        if (ok) return;
        ++failures;
        std::printf("FAIL %s\n", what);
    }

    void i32(std::string& s, int32_t v) { s.append(reinterpret_cast<const char*>(&v), 4); }
    void name(std::string& s, const char* n)
    {
        i32(s, static_cast<int32_t>(std::strlen(n) + 1));
        s.append(n);
        s.push_back('\0');
    }
}

int main()
{
    // Tagged, as read from a mounted cable at the host (21:05): ByteData,
    // ArrayProperty (1 type parameter) of ByteProperty (none), a zero byte,
    // size, flag, count, the bytes, then the next field.
    const std::string props = "\x0a\x00\x00\x00" "BuildItem" + std::string(1, '\0') + "rest-of-it";
    std::string rec = "head bytes";
    // A component's own ByteData first (a signal chip has six): not this one.
    name(rec, "ByteData");
    name(rec, "ArrayProperty");
    i32(rec, 1);
    name(rec, "ByteProperty");
    i32(rec, 0);
    rec.push_back('\0');
    i32(rec, 7 + 4);
    rec.push_back('\0');
    i32(rec, 7);
    rec += "compone";
    name(rec, "ByteData");
    name(rec, "ArrayProperty");
    i32(rec, 1);
    name(rec, "ByteProperty");
    i32(rec, 0);
    rec.push_back('\0');
    i32(rec, static_cast<int32_t>(props.size() + 4));
    rec.push_back('\0');
    i32(rec, static_cast<int32_t>(props.size()));
    const size_t at = rec.size();
    rec += props;
    name(rec, "Version");
    name(rec, "UInt16Property");
    rec += std::string("\x00\x00\x00\x00\x02\x00\x00\x00\x00\x1f\x00", 11);
    name(rec, "None");
    size_t count = 0;
    expect(props_at(rec, count) == at, "tagged: the bytes after the count");
    expect(count == props.size(), "tagged: their count");

    // Older: the bytes last, then a uint16 version.
    std::string old = "head";
    i32(old, static_cast<int32_t>(props.size()));
    const size_t oldAt = old.size();
    old += props;
    old += std::string("\x1f\x00", 2);
    expect(props_at(old, count) == oldAt && count == props.size(), "older: the array before the version");

    // Neither: nothing.
    expect(props_at(std::string("no record here at all"), count) == std::string_view::npos, "none: npos");
    // A count running past the record is not taken.
    // The actor's block cut short: neither it nor the component's before it.
    std::string cut = rec.substr(0, at + 3);
    expect(props_tagged(cut, count) == std::string_view::npos, "cut: not the component's block either");

    if (failures == 0) std::printf("ok\n");
    return failures == 0 ? 0 : 1;
}
