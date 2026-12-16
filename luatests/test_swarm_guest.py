"""swarms.lua, guest (audit #42): a copy the game destroyed (unloaded, killed)
stayed in copies until the next scan, and a swp, swd or swa in between read
or killed its key (GetParticle on a freed slot crashed UE4SS). The handlers
now only note what the host said; the scan, which has just found the keys
alive, reads, moves and kills."""

GUEST = '''
clock = 100
sent = {}
local function v3(x, y, z) return { X = x, Y = y, Z = z } end
-- The handler's particles: key -> location. A key not in parts is dead.
parts = {}
nextKey = 100
deadReads, deadKills, calls = 0, 0, 0
local tpl = { IsValid = function() return true end, GetFullName = function() return "T /Game/T.T" end }
h = { IsValid = function() return true end }
function h:GetFullName() return "VoyageSwarmHandler /Game/W.W:PersistentLevel.H" end
function h:GetParticlesInSphere(c, r, out) for k in pairs(parts) do out[#out + 1] = k end end
-- As the game has it: the kill list is as long as the most active particles at
-- the start of a handler tick (one per frame); a kill past its end writes
-- into memory that is not the list's (crashes).
frame, room, queued, crashes = 1, 0, 0, 0
setmetatable(h, { __index = function(_, k)
    if k ~= "ActiveParticles" then return nil end
    local list = {} for key in pairs(parts) do list[#list + 1] = key end
    return list
end })
function nextFrame(n)
    for _ = 1, n or 1 do frame, queued, room = frame + 1, 0, math.max(room, #h.ActiveParticles) end
end
KSL = { GetFrameCount = function() return frame end }
function h:GetParticle(k)
    calls = calls + 1
    if not parts[k] then deadReads = deadReads + 1 error("freed slot") end
    return { Location = parts[k], Velocity = v3(0, 0, 0), Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, SwarmTemplate = tpl }
end
function h:KillParticle(k)
    calls = calls + 1
    if not parts[k] then deadKills = deadKills + 1 return end
    queued = queued + 1
    if queued > room then crashes = crashes + 1 end
    parts[k] = nil
end
function h:SpawnParticle(spec)
    nextKey = nextKey + 1
    parts[nextKey] = v3(spec.Location.X, spec.Location.Y, spec.Location.Z)
    return nextKey
end
FindObjects = function(_, cls) if cls == "VoyageSwarmHandler" then return { h } end return {} end
StaticFindObject = function(path)
    if path == "/Game/W.W:PersistentLevel.H" then return h end
    if path == "/Game/T.T" then return tpl end
    if path == "/Script/Engine.Default__KismetSystemLibrary" then return KSL end
end
RegisterHook = function() end
local pawn = { K2_GetActorLocation = function() return v3(0, 0, 0) end }
local fakeNet = { HOST = 1 }
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendHost(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendTo(_, kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
swarms = require("swarms")
swarms.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, false)
-- The tests below are about a handler that has had many creatures already.
swarms.room.max, room = 50, 50
function scan() clock = clock + 0.5 nextFrame(10) swarms.tick() end
function swn(hk, x) swarms.handle({ "swn", "1", hk, "/Game/T.T", tostring(x), "0", "0", "0", "0", "0", "0", "0", "0", "1", "0", from = 1 }) end
function swp(hk, x) swarms.handle({ "swp", "1", hk .. "=" .. x .. ",0,0", from = 1 }) end
function copyAt(x)
    for k, l in pairs(parts) do if l.X == x then return k end end
end
'''


def _guest(game):
    game.run(GUEST)
    game.run("scan()")                    # the first scan: the baseline starts
    return game.lua.globals()


def test_swp_for_a_copy_gone_since_the_scan_reads_nothing(game):
    _guest(game)
    game.run('swn("900", 1000) scan()')
    k = game.eval("copyAt(1000)")
    assert k is not None
    game.run("parts[%d] = nil" % k)        # unloaded: the game destroyed it
    game.run('swp("900", 1000)')
    assert game.eval("deadReads") == 0 and game.eval("deadKills") == 0
    game.run("scan()")
    assert game.eval("deadReads") == 0 and game.eval("deadKills") == 0


def test_drift_is_corrected_in_the_scan_without_dead_keys(game):
    _guest(game)
    game.run('swn("901", 1000) scan()')
    old = game.eval("copyAt(1000)")
    game.run('calls = 0 swp("901", 4000)')
    assert game.eval("calls") == 0         # the handler only notes it
    game.run("clock = clock + 6 scan()")   # past REMAKE_GAP
    assert game.eval("parts[%d]" % old) is None
    assert game.eval("copyAt(4000)") is not None
    assert game.eval("deadReads") == 0 and game.eval("deadKills") == 0


def test_drift_after_the_copy_vanished_makes_it_again_without_dead_keys(game):
    _guest(game)
    game.run('swn("902", 1000) scan()')
    k = game.eval("copyAt(1000)")
    game.run('parts[%d] = nil swp("902", 2000) clock = clock + 6 scan()' % k)
    assert game.eval("copyAt(2000)") is not None
    assert game.eval("deadReads") == 0 and game.eval("deadKills") == 0


def test_swd_kills_in_the_scan_not_in_the_handler(game):
    _guest(game)
    game.run('swn("903", 1000) swn("904", 1500) scan()')
    dead, alive = game.eval("copyAt(1000)"), game.eval("copyAt(1500)")
    game.run("parts[%d] = nil calls = 0" % dead)
    game.run('swarms.handle({ "swd", "1", "903", from = 1 }) swarms.handle({ "swd", "1", "904", from = 1 })')
    assert game.eval("calls") == 0
    assert game.eval("parts[%d]" % alive) is not None
    game.run("scan()")
    assert game.eval("parts[%d]" % alive) is None
    assert game.eval("deadKills") == 0 and game.eval("deadReads") == 0


def test_swa_touches_no_key_in_the_handler(game):
    _guest(game)
    game.run("clock = clock + 21")          # past the baseline: new particles are the guest's doing
    # The guest's own new particle next to it goes to the host (swg).
    game.run("parts[50] = { X = 10, Y = 0, Z = 0 } scan()")
    assert any(l.startswith("swg|50|") for l in game.eval("sent").values())
    game.run('calls = 0 swarms.handle({ "swa", "1", "50", "905", from = 1 })')
    assert game.eval("calls") == 0
    game.run("scan()")                       # its fields are read here, alive
    # Taken as the host's 905: a drift line for it moves it.
    game.run('swp("905", 5000) clock = clock + 6 scan()')
    assert game.eval("copyAt(5000)") is not None
    assert game.eval("deadReads") == 0 and game.eval("deadKills") == 0


def test_swa_for_one_already_copied_retires_the_own_in_the_scan(game):
    _guest(game)
    game.run('swn("906", 3000) scan()')
    game.run("clock = clock + 21 parts[51] = { X = 20, Y = 0, Z = 0 } scan()")
    game.run("parts[51] = nil calls = 0")    # gone meanwhile
    game.run('swarms.handle({ "swa", "1", "51", "906", from = 1 })')
    assert game.eval("calls") == 0
    game.run("scan()")
    assert game.eval("deadKills") == 0 and game.eval("deadReads") == 0
    # A live duplicate goes in the scan.
    game.run("parts[52] = { X = 30, Y = 0, Z = 0 } scan()")
    game.run('swarms.handle({ "swa", "1", "52", "906", from = 1 }) scan()')
    assert game.eval("parts[52]") is None


def test_host_kills_a_guests_kill_in_its_scan(game):
    game.run(GUEST.replace("function() return clock end, false)", "function() return clock end, true)"))
    game.run("parts[7] = { X = 10, Y = 0, Z = 0 } parts[8] = { X = 20, Y = 0, Z = 0 } scan()")
    assert any(l.startswith("swn|7|") for l in game.eval("sent").values())
    game.run('calls = 0 swarms.handle({ "swk", "1", "7", from = 2 }) swarms.handle({ "swk", "1", "8", from = 2 })')
    assert game.eval("calls") == 0
    game.run("parts[8] = nil scan()")       # 8 died on its own before the scan
    assert game.eval("parts[7]") is None
    assert game.eval("deadKills") == 0 and game.eval("deadReads") == 0
    swd = [l for l in game.eval("sent").values() if l.startswith("swd|")]
    assert sorted(swd) == ["swd|7", "swd|8"]
