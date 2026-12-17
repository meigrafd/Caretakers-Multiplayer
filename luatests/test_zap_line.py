"""zap.lua's compact zap line (P15): a header with mesh, material and the
rays' scales at a shot's start and every 0.5 s, the rays alone in between,
"zap|0" at the end; the receiver sets the scales only when they change."""

SETUP = '''
clock = 10
sent, calls = {}, {}
package.preload.UEHelpers = function() return {} end
package.loaded.gear = { weaponPaths = { "/W.W" } }
local function v(x, y, z) return { X = x, Y = y, Z = z } end
ray = { visible = false, sx = 100 }
function ray:IsValid() return true end
function ray:IsVisible() return self.visible end
function ray:GetFullName() return "SplineMeshComponent /W.W:Ray1" end
function ray:GetStartPosition() return v(self.sx, 200, 300) end
function ray:GetStartTangent() return v(1, 0, 0) end
function ray:GetEndPosition() return v(self.sx + 50, 210, 290) end
function ray:GetEndTangent() return v(0, 1, 0) end
function ray:GetStartScale() return { X = 0.5, Y = 0.5 } end
function ray:GetEndScale() return { X = 0.25, Y = 0.25 } end
function ray:K2_GetComponentScale() return v(1, 1, 1) end
function ray:GetForwardAxis() return 0 end
function ray:GetMaterial() return { IsValid = function() return true end, GetFullName = function() return "M /M.M" end } end
ray.StaticMesh = { IsValid = function() return true end, GetFullName = function() return "SM /S.S" end }
-- The weapon hangs at a hand socket (zap's own hand check, P25) until a test
-- puts it away; only its spline components are rays.
weaponSocket = "hand_r"
rayLooks = 0
local weapon = { IsValid = function() return true end, GetAddress = function() return 5 end }
weapon.RootComponent = { GetAttachSocketName = function() return { ToString = function() return weaponSocket end } end }
function weapon:K2_GetComponentsByClass(cls)
    if cls and cls.path == "/Script/Engine.SplineMeshComponent" then return { ray } end
    return {}
end
StaticFindObject = function(path)
    if path == "/W.W:Ray1" then rayLooks = rayLooks + 1 end
    if path == "/W.W" then return weapon end
    if path == "/W.W:Ray1" then return ray end
    if path:find("^/Puppet") then return comps[path] end
    if path == "/S.S" or path == "/M.M" then return { IsValid = function() return true end, path = path } end
    return { IsValid = function() return true end, path = path }
end
LoadAsset = StaticFindObject
FName = function(s) return s end
local fakeNet = {}
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendSure(kind, ...) sent[#sent + 1] = "SURE " .. table.concat({ kind, ... }, "|") end
zap = require("zap")
zap.init(fakeNet, function() end, function() return {} end, function() return clock end)

-- Receiving side: a puppet that makes recording spline components.
comps, made = {}, 0
puppet = { GetAddress = function() return 77 end }
function puppet:AddComponentByClass()
    made = made + 1
    local c = { path = "/Puppet.P:Ray" .. made }
    function c:IsValid() return true end
    function c:GetFullName() return "SplineMeshComponent " .. self.path end
    for _, fn in ipairs({ "SetMobility", "SetCollisionEnabled", "SetStaticMesh", "SetMaterial", "SetWorldScale3D",
            "SetForwardAxis", "SetStartScale", "SetEndScale", "SetStartAndEnd", "SetVisibility" }) do
        c[fn] = function(self, ...) calls[#calls + 1] = { fn, ... } end
    end
    comps[c.path] = c
    return c
end
zap.peers = { puppet = function(id) return puppet end }
function count(fn)
    local n = 0
    for _, c in ipairs(calls) do if c[1] == fn then n = n + 1 end end
    return n
end
function recv(line, from)
    local fields = {}
    for p in (line .. "|"):gmatch("([^|]*)|") do fields[#fields + 1] = p end
    table.insert(fields, 2, "1")      -- the sequence number net.lua keeps in msg[2]
    fields.from = from or 2
    zap.handle(fields)
    if not hold then zap.drawPending() end      -- a frame between lines
end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def _sent(g):
    out, i = [], 1
    while g.sent[i] is not None:
        out.append(g.sent[i])
        i += 1
    return out


def test_shot_sends_header_then_rays_then_stop(game):
    g = _setup(game)
    game.run('ray.visible = true')
    for i in range(20):                  # 0.66 s of frames at 30 a second
        game.run(f'clock = {10 + i / 30} ray.sx = 100 + {i} zap.frame()')
    game.run('ray.visible = false clock = 11 zap.frame()')
    lines = _sent(g)
    assert lines[0] == "SURE zap|H|/S.S|/M.M|0.5000,0.5000,0.2500,0.2500,0,1.0000,1.0000,1.0000|100,200,300,1,0,0,50,10,-10,0,1,0"
    # The first 0.3 s every line has the header (a resent first line comes
    # after them and is dropped as older), unreliably after the first.
    assert lines[1].startswith("zap|H|") and lines[2].startswith("zap|H|")
    assert lines[1].endswith(("|103,200,300,1,0,0,50,10,-10,0,1,0", "|104,200,300,1,0,0,50,10,-10,0,1,0"))
    rays = [ln for ln in lines if ln.startswith("zap|-|")]
    assert rays and all(ln.startswith("zap|-|") for ln in lines[lines.index(rays[0]):-1])
    headers = [ln for ln in lines if "|H|" in ln]
    assert 3 <= len(headers) <= 4
    assert lines[-1] == "SURE zap|0"
    # Much shorter than the old line with every scale in every ray.
    assert len(rays[0]) < 60


def test_lost_first_line_is_covered_by_the_next_header(game):
    g = _setup(game)
    game.run('ray.visible = true')
    for i in range(7):
        game.run(f'clock = {10 + i / 30} zap.frame()')
    lines = _sent(g)
    second = next(ln for ln in lines[1:] if ln.startswith("zap|"))
    # The first (reliable) line lost: the next one alone draws the shot.
    game.run(f'recv("{second}")')
    assert game.eval('made') == 1 and game.eval('count("SetWorldScale3D")') == 1


def test_receiver_sets_scales_once_and_moves_rays(game):
    g = _setup(game)
    game.run('recv("zap|-|1,2,3,1,0,0,5,5,5,0,1,0")')      # no header yet: nothing drawn
    assert game.eval('made') == 0
    game.run('recv("zap|H|/S.S|/M.M|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    game.run('recv("zap|-|110,200,300,1,0,0,50,10,-10,0,1,0")')
    game.run('recv("zap|-|120,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('made') == 1
    assert game.eval('count("SetWorldScale3D")') == 1
    assert game.eval('count("SetStartAndEnd")') == 3
    assert game.eval('count("SetVisibility")') == 1
    # The end is sent relative to the start.
    last = game.eval('(function() for i = #calls, 1, -1 do if calls[i][1] == "SetStartAndEnd" then return calls[i] end end end)()')
    assert (last[4]["X"], last[4]["Y"], last[4]["Z"]) == (170, 210, 290)
    game.run('recv("zap|0")')
    assert game.eval('count("SetVisibility")') == 2       # hidden at the stop
    # The next shot's rays without its header: this shot's header is not used.
    game.run('recv("zap|-|130,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('count("SetStartAndEnd")') == 3


def test_nothing_in_the_hand_reads_no_rays(game):
    """P25: with no weapon in the hand the rays are not polled at all, and a
    weapon put away during a shot still ends it (zap 0, reliably)."""
    g = _setup(game)
    game.run('weaponSocket = "back"')
    for i in range(10):
        game.run(f'clock = {10 + i / 30} zap.frame()')
    assert game.eval('rayLooks') == 0 and _sent(g) == []
    game.run('weaponSocket = "hand_r" ray.visible = true clock = 11 zap.frame()')
    assert _sent(g)[0].startswith("SURE zap|H|")
    # Put away while the rays still show: the shot is ended.
    game.run('weaponSocket = "back" clock = 11.2 zap.frame()')
    assert _sent(g)[-1] == "SURE zap|0"
    looks = game.eval('rayLooks')
    for i in range(5):
        game.run(f'clock = {11.3 + i / 30} zap.frame()')
    assert game.eval('rayLooks') == looks


def test_header_without_a_puppet_is_kept_for_the_rays_after_it(game):
    # Header read before the puppet check: one that came while the puppet was
    # being made again was lost, and the ray lines after it drew nothing.
    g = _setup(game)
    game.run('saved = puppet puppet = nil')
    game.run('recv("zap|H|/S.S|/M.M|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('made') == 0
    game.run('puppet = saved')
    game.run('recv("zap|-|110,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('made') == 1 and game.eval('count("SetWorldScale3D")') == 1


def test_rays_that_stand_still_go_out_only_with_the_header(game):
    # Rays shown but not moving were sent 10 times a second all the same;
    # now only the header (every 0.5 s) carries them, and a move goes at once.
    g = _setup(game)
    game.run('ray.visible = true')
    for i in range(60):                  # 2 s at 30 frames a second, rays still
        game.run(f'clock = {10 + i / 30} zap.frame()')
    lines = _sent(g)
    assert lines and all("|H|" in ln for ln in lines)
    assert len(lines) <= 9                # was 20
    game.run('ray.sx = 140 clock = 12.1 zap.frame()')
    assert _sent(g)[-1] == "zap|-|140,200,300,1,0,0,50,10,-10,0,1,0"


def test_receiver_keeps_a_still_beam_between_headers(game):
    g = _setup(game)
    game.run('recv("zap|H|/S.S|/M.M|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    shown = game.eval('count("SetVisibility")')
    game.run('clock = clock + 0.6 zap.frame()')       # the next header is due after 0.5 s
    assert game.eval('count("SetVisibility")') == shown
    game.run('clock = clock + 0.3 zap.frame()')       # no line at all: hidden
    assert game.eval('count("SetVisibility")') == shown + 1


def test_a_lasting_shot_error_is_logged_once_per_window(game):
    # Audit #32: zap.frame runs every frame while a weapon is held; a poll
    # that fails each time was a log line each frame. Folded now (faults.lua,
    # its clock is os.clock, the game's clock here): one line per 5 s.
    game.run(SETUP)
    game.run('''
        logs = {}
        function mklog(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
        faults = require("faults")
        faults.init(mklog)
        zap.peers.onLeave, zap.peers.onPuppet = function() end, function() end
        zap.init({ send = function() end, sendSure = function() end }, mklog, function() return {} end, function() return clock end)
        local w = StaticFindObject("/W.W")
        w.IsA = function() return true end
        w.GetClass = function() error("no class here") end
        local old = w.K2_GetComponentsByClass
        function w:K2_GetComponentsByClass(cls)
            if cls and cls.path == "/Script/Engine.SplineMeshComponent" then return old(self, cls) end
            error("no sounds here")
        end
        function lines()
            local n = 0
            for _, l in ipairs(logs) do if l:find("shot error", 1, true) then n = n + 1 end end
            return n
        end
    ''')
    game.clock = 100.0
    for i in range(30):
        game.run(f'clock = {10 + i / 30} zap.frame()')
    assert game.eval('lines()') == 1
    assert "shot error x" in game.eval('faults.repeats()')
    game.clock = 106.0
    for i in range(30):
        game.run(f'clock = {11 + i / 30} zap.frame()')
    assert game.eval('lines()') == 2


def test_lines_of_one_tick_are_drawn_once_and_a_still_ray_is_not_rebuilt(game):
    """2026-12-11: a guest's held beam cost the host up to 23 ms a line. The
    lines of one tick are drawn once (the newest), and a ray where it was is
    not given its place again (SetStartAndEnd rebuilds the spline mesh)."""
    _setup(game)
    game.run('recv("zap|H|/S.S|/M.M|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('count("SetStartAndEnd")') == 1
    game.run('''
        hold = true
        recv("zap|-|110,200,300,1,0,0,50,10,-10,0,1,0")
        recv("zap|-|120,200,300,1,0,0,50,10,-10,0,1,0")
        hold = false
        zap.drawPending()
    ''')
    assert game.eval('count("SetStartAndEnd")') == 2
    last = game.eval('(function() for i = #calls, 1, -1 do if calls[i][1] == "SetStartAndEnd" then return calls[i] end end end)()')
    assert last[2]["X"] == 120
    game.run('recv("zap|-|120,200,300,1,0,0,50,10,-10,0,1,0")')    # the same place again
    assert game.eval('count("SetStartAndEnd")') == 2
    assert game.eval('made') == 1


def test_a_material_that_does_not_load_is_not_loaded_again_each_line(game):
    """2026-12-12: 739 ms in 5 s while a guest fired, none of it in the timed
    parts: the sender's material (made at run time, no asset) was looked for
    with LoadAsset at every line drawn."""
    _setup(game)
    game.run('''
        loads = 0
        local find = StaticFindObject
        StaticFindObject = function(p) if p == "/Transient.MID" then return nil end return find(p) end
        LoadAsset = function(p) loads = loads + 1 return nil end
    ''')
    game.run('recv("zap|H|/S.S|/Transient.MID|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    for x in range(110, 160, 10):
        game.run('recv("zap|-|%d,200,300,1,0,0,50,10,-10,0,1,0")' % x)
    assert game.eval('loads') == 1
    assert game.eval('count("SetStartAndEnd")') == 6


def test_a_material_still_loading_is_waited_for_not_given_up(game):
    """The beam's mesh and material come in the background (assets.lua): the
    lines drawn meanwhile go without, nothing is loaded the old way and the
    path is not marked as one that does not load."""
    _setup(game)
    game.run('''
        loads, here = 0, false
        LoadAsset = function(p) loads = loads + 1 return nil end
        local assets = require("assets")
        assets.want = function(p)
            if p ~= "/New.M" or here then return { IsValid = function() return true end, path = p } end
            return nil
        end
        assets.pending = function(p) return p == "/New.M" and not here end
    ''')
    game.run('recv("zap|H|/S.S|/New.M|0.5,0.5,0.25,0.25,0,1,1,1|100,200,300,1,0,0,50,10,-10,0,1,0")')
    game.run('recv("zap|-|110,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('count("SetStartAndEnd")') == 2
    assert game.eval('count("SetMaterial")') == 0 and game.eval('loads') == 0
    game.run('here = true recv("zap|-|120,200,300,1,0,0,50,10,-10,0,1,0")')
    assert game.eval('count("SetMaterial")') == 1 and game.eval('loads') == 0
