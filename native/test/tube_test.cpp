// tube_geo.hpp alone: a tube made along a route and read back, the game's own
// layout (ring of the probe 2026-12-17), the line format, refused input.
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "../src/tube_geo.hpp"

using namespace coopsync::tube::geo;

namespace
{
    int failures = 0;

    void expect(bool ok, const char* what)
    {
        if (ok) return;
        ++failures;
        std::printf("FAIL %s\n", what);
    }

    bool near(V3 a, V3 b, double eps) { return len(sub(a, b)) <= eps; }

    // (d0 x d1) . t of ring r: below 0 when the ring goes clockwise looking along t.
    double turn(const std::vector<V3>& pos, int ring, int r, V3 c, V3 t)
    {
        const V3 d0 = sub(pos[static_cast<size_t>(r * ring)], c), d1 = sub(pos[static_cast<size_t>(r * ring + 1)], c);
        return dot(cross(d0, d1), t);
    }
} // namespace

int main()
{
    // A route with a corner and a rise.
    std::vector<V3> pts;
    for (int i = 0; i < 20; ++i) pts.push_back({i * 10.0, 0, 0});
    for (int i = 1; i < 20; ++i) pts.push_back({190.0, i * 10.0, i * 2.0});
    Mesh m;
    expect(build(pts, 10, 6, m), "build");
    const int rings = static_cast<int>(pts.size());
    expect(static_cast<int>(m.pos.size()) == rings * 11, "vertices: rings of sides + 1");
    expect(static_cast<int>(m.tri.size()) == (rings - 1) * 60, "indices: two triangles a side between rings");
    expect(m.uv.size() == m.pos.size() * 2 && m.normal.size() == m.pos.size(), "normals and UVs a vertex");
    expect(sides_of(static_cast<int>(m.pos.size()), static_cast<int>(m.tri.size()), m.tri.data()) == 10, "sides found again");
    for (int r = 0; r < rings; ++r) expect(near(m.pos[static_cast<size_t>(r * 11 + 10)], m.pos[static_cast<size_t>(r * 11)], 1e-9), "seam vertex on the first");
    std::vector<V3> back;
    double radius = 0;
    centers(static_cast<int>(m.pos.size()), 10, [&](int i) { return m.pos[static_cast<size_t>(i)]; }, back, radius);
    expect(back.size() == pts.size(), "one point a ring");
    bool same = true;
    for (size_t i = 0; i < pts.size() && i < back.size(); ++i) same = same && near(pts[i], back[i], 1e-6);
    expect(same, "middle line read back");
    expect(std::fabs(radius - 6) < 1e-6, "radius read back");
    // Every vertex 6 from its point and the normal pointing out.
    bool round = true;
    for (int r = 0; r < rings; ++r)
        for (int k = 0; k <= 10; ++k)
        {
            const V3 d = sub(m.pos[static_cast<size_t>(r * 11 + k)], pts[static_cast<size_t>(r)]);
            round = round && std::fabs(len(d) - 6) < 1e-6 && near(mul(d, 1.0 / 6), m.normal[static_cast<size_t>(r * 11 + k)], 1e-9);
        }
    expect(round, "round, normals out");
    // Turned as the game turns its rings: clockwise looking along the route.
    bool cw = true;
    for (int r = 0; r + 1 < rings; ++r) cw = cw && turn(m.pos, 11, r, pts[static_cast<size_t>(r)], sub(pts[static_cast<size_t>(r + 1)], pts[static_cast<size_t>(r)])) < 0;
    expect(cw, "rings clockwise along the route");
    // The game's first ring as read (cm, rounded) and the next ring's middle.
    const std::vector<V3> game = {{2, -5, 2}, {1, -5, -2}, {0, -3, -5}, {-1, 0, -6}, {-2, 3, -5}, {-2, 5, -2}, {-1, 5, 2}, {0, 3, 5}, {1, 0, 6}, {2, -3, 5}};
    const V3 next{-28.4, -9.6, 4.2};
    expect(turn(game, 10, 0, V3{0, 0, 0}, next) < 0, "the game's ring is clockwise too");
    // Points on top of each other keep the last direction.
    std::vector<V3> twice = {{0, 0, 0}, {0, 0, 0}, {10, 0, 0}, {10, 0, 0}, {20, 0, 0}};
    expect(build(twice, 10, 6, m), "build with points on top of each other");
    bool finite = true;
    for (const auto& p : m.pos) finite = finite && std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z);
    expect(finite, "no NaN from points on top of each other");
    // Refused.
    expect(!build({{0, 0, 0}}, 10, 6, m), "one point");
    expect(!build({{0, 0, 0}, {0, 0, 0}}, 10, 6, m), "no direction");
    expect(!build(pts, 2, 6, m), "two sides");
    expect(!build(pts, 10, 0, m), "radius 0");
    const int32_t wrong[6] = {0, 11, 1, 11, 12, 1};
    expect(sides_of(495, 2640, wrong) == 0, "another index order");
    const int32_t right[6] = {0, 1, 11, 11, 1, 12};
    expect(sides_of(495, 2640, right) == 10, "the game's 495/2640");
    expect(sides_of(891, 4800, right) == 10, "the game's 891/4800");
    expect(sides_of(495, 2641, right) == 0, "an index too many");
    // The line: first point, then steps.
    std::vector<V3> got;
    expect(parse("10,-20,30;1,0,-1;0,5,0", got) && got.size() == 3 && near(got[2], V3{11, -15, 29}, 0), "line read");
    expect(parse("1,2,3;", got) && got.size() == 1, "a trailing ;");
    expect(!parse("", got), "empty line");
    expect(!parse("1,2", got), "two numbers");
    expect(!parse("1,2,x", got), "not a number");
    expect(!parse("1;2;3", got), "wrong separators");
    expect(!parse("1234567890,0,0", got), "too long a number");
    std::string many;
    for (int i = 0; i <= RINGS_MAX; ++i) many += "1,1,1;";
    expect(!parse(many, got), "too many points");
    std::printf(failures ? "tube: %d failed\n" : "tube: ok\n", failures);
    return failures ? 1 : 0;
}
