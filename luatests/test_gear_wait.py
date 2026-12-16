"""gear.lua: another player's equipment on that player's puppet waits for the
assets it shows (assets.lua). While a mesh or one of the materials of a piece
is still loading, no component is made for the piece and the list counts as
not shown (w.shownList = nil, w.resume = wanted), so the next poll tries
again; a piece whose asset does not load (not even pending) is not waited
for. Reached through the public functions: M.handle stores the list, M.tick
puts it on the puppet via M.peers.each -> showOnPuppet."""

SETUP = '''
    clock = 100
    LOGS = {}
    -- The globals the game provides and the tests stand in for.
    StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
    FName = function(s) return s end
    Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
    -- The puppet that makes recording components (as in the zap tests).
    made, calls = 0, {}
    puppet = { GetAddress = function() return 77 end, body = {} }
    function puppet:IsValid() return true end
    function puppet:AddComponentByClass(cls)
        made = made + 1
        local c = { path = "/Puppet.P:Comp" .. made }
        function c:IsValid() return true end
        function c:GetFullName() return "StaticMeshComponent " .. self.path end
        for _, fn in ipairs({ "SetStaticMesh", "SetSkeletalMeshAsset", "SetMaterial", "SetRelativeScale3D",
                "K2_AttachToComponent", "K2_SetRelativeLocationAndRotation", "SetCollisionEnabled",
                "SetLeaderPoseComponent" }) do
            c[fn] = function(self, ...) calls[#calls + 1] = { fn, ... } end
        end
        return c
    end
    function count(fn)
        local n = 0
        for _, c in ipairs(calls) do if c[1] == fn then n = n + 1 end end
        return n
    end
    -- Was a call made with exactly these arguments? (Object identity.)
    function findCall(fn, ...)
        local want = { ... }
        for _, c in ipairs(calls) do
            if c[1] == fn then
                local ok = true
                for i = 1, select("#", ...) do if c[i + 1] ~= want[i] then ok = false end end
                if ok then return true end
            end
        end
        return false
    end
    -- gear holds the module table of assets, so want/pending can be replaced
    -- on it after the require (as in the zap test of a material loading).
    package.loaded.anim = { mesh = function(p) return p.body end }
    gear = require("gear")
    assets = require("assets")
    gear.peers = {
        each = function(fn) fn(2, puppet) end,
        ids = function() return { 2 } end,
        onLeave = function() end,
        onPuppet = function() end,
    }
    gear.init({ send = function() end }, function(fmt, ...) LOGS[#LOGS + 1] = string.format(fmt, ...) end,
        function() return {} end, function() return clock end, function() return puppet end)
    -- A list received for player 2, then one poll of the mod loop.
    function recv(list)
        local msg = { "gear", "1", list }
        msg.from = 2
        gear.handle(msg)
    end
    function poll() clock = clock + 1.1 gear.tick() end
'''

MESH = '{ IsValid = function() return true end, path = "/Game/Props/Mesh.M" }'


def test_a_piece_whose_mesh_is_still_loading_is_put_on_when_it_is_in(game):
    game.run(SETUP)
    game.run(f'''
        MESH = {MESH}
        LOADING = true
        assets.want = function(p)
            if p == "/Game/Props/Mesh.M" then
                if LOADING then return nil end
                return MESH
            end
            return nil
        end
        assets.pending = function(p) return p == "/Game/Props/Mesh.M" and LOADING end
        recv("S,/Game/Props/Mesh.M,hand_r,0,0,0,0,0,0,1,1,1,-")
    ''')
    game.run("poll()")
    # The mesh is on its way: the piece waits, nothing is made on the puppet.
    assert game.eval("made") == 0 and game.eval('count("SetStaticMesh")') == 0
    # The load finishes: the next poll of the same list puts the piece on.
    game.run('LOADING = false poll()')
    assert game.eval("made") == 1
    assert game.eval('count("SetStaticMesh")') == 1
    assert game.eval('findCall("SetStaticMesh", MESH)') is True


def test_a_material_of_a_piece_still_loading_holds_the_piece_back(game):
    game.run(SETUP)
    game.run(f'''
        MESH = {MESH}
        MAT = {{ IsValid = function() return true end, path = "/Game/Mats/Mat.A" }}
        HERE = false
        assets.want = function(p)
            if p == "/Game/Props/Mesh.M" then return MESH end
            if p == "/Game/Mats/Mat.A" then
                if HERE then return MAT end
                return nil
            end
            return nil
        end
        assets.pending = function(p) return p == "/Game/Mats/Mat.A" and not HERE end
        recv("S,/Game/Props/Mesh.M,hand_r,0,0,0,0,0,0,1,1,1,/Game/Mats/Mat.A")
    ''')
    game.run("poll()")
    # The mesh is there but one material is not: the piece waits for all of it.
    assert game.eval("made") == 0
    game.run('HERE = true poll()')
    assert game.eval("made") == 1
    assert game.eval('count("SetMaterial")') == 1
    assert game.eval('findCall("SetMaterial", 0, MAT)') is True


def test_a_piece_that_does_not_load_is_not_waited_for(game):
    game.run(SETUP)
    game.run('''
        ASKED = 0
        assets.want = function(p) ASKED = ASKED + 1 return nil end
        assets.pending = function(p) return false end
        recv("S,/Game/Gone.Mesh,hand_r,0,0,0,0,0,0,1,1,1,-")
    ''')
    game.run("poll()")
    # Not pending and nothing handed out: no component, the piece is left.
    assert game.eval("made") == 0
    assert game.eval("ASKED") == 1
    # The same list again: the piece that does not load is not asked for again.
    game.run("poll()")
    assert game.eval("made") == 0
    assert game.eval("ASKED") == 1

def test_the_scope_laser_beam_and_its_hit_dot_stay_off_the_list(game):
    # They changed length each frame: 502 rebuilds in 15 minutes, and the
    # weapon's own meshes waited behind them (2026-12-14).
    game.run(SETUP)
    game.run('''
    function asset(n) return { GetFName = function() return { ToString = function() return n end } end } end
    ''')
    assert game.eval('gear.skipped(asset("SM_Weapon_Scope_Beam"))') is True
    assert game.eval('gear.skipped(asset("SM_Weapon_Scope_Laser_Hit"))') is True
    assert game.eval('gear.skipped(asset("SM_Weapon_Scope_Optical"))') is False
