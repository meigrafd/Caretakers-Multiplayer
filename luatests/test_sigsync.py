"""Signal modules' settings (sigsync.lua): the module's own saved properties,
the last ByteData of its save record, go over whole and are put into the
other games' module; a block set from another game is not sent back
(user 2026-12-17: a chip's program set at the host stayed old at the guests)."""
import struct

SETUP = '''
package.loaded.native = {
    persistOn = true, records = {}, applied = {},
    first = function() return { IsValid = function() return true end } end,
    all = function(cls) if cls == "VoyageModuleSignalChipActor" then return { chip } end return {} end,
    saveBytes = function(ps, comp) return package.loaded.native.records[1] end,
    applyProps = function(ps, a, rec)
        table.insert(package.loaded.native.applied, rec)
        package.loaded.native.records[1] = rec -- the game writes what it took
        return true
    end,
}
StaticFindObject = function() return { IsValid = function() return true end } end
comp = { IsValid = function() return true end }
chip = { programs = 0 }
function chip:IsValid() return true end
function chip:K2_GetActorLocation() return { X = 100, Y = 0, Z = 0 } end
function chip:GetComponentByClass() return comp end
function chip:GetClass() return { GetFName = function() return { ToString = function() return "Chip" end } end } end
function chip:IsA() return true end
function chip:GetProgram() return "p" end
function chip:SetProgram() self.programs = self.programs + 1 end
package.loaded.power = { keyOf = function() return "i-5" end, resolveKey = function(k) if k == "i-5" then return chip end end }
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
sent = {}
net = { me = 1, send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
sig = require("sigsync")
sig.reset()
sig.init(net, function() end, function() return { Pawn = pawn } end)
sig.CFG.EVERY = 0
function round() sig.tick() sig.tick() end
'''


def raw(v):
    return v.encode("latin-1") if isinstance(v, str) else v


def name(n):
    b = n.encode() + b"\0"
    return struct.pack("<i", len(b)) + b


def record(props, component=b"comp"):
    def block(p):
        return (name("ByteData") + name("ArrayProperty") + struct.pack("<i", 1) + name("ByteProperty")
                + struct.pack("<i", 0) + b"\0" + struct.pack("<i", len(p) + 4) + b"\0" + struct.pack("<i", len(p)) + p)
    return b"head" + block(component) + block(props) + name("Version") + b"\0\x1f\0" + name("None")


def test_the_actors_block_is_the_last_one(game):
    game.run(SETUP)
    g = game.lua.globals()
    g.REC = record(b"program bytes")
    assert raw(game.eval('sig.propsOf(REC)')) == b"program bytes"
    # And the record made for the DLL reads back the same.
    assert raw(game.eval('sig.propsOf(sig.recordOf("x\\0y"))')) == b"x\0y"


def test_a_change_is_sent_once_and_the_first_look_is_kept(game):
    game.run(SETUP)
    g = game.lua.globals()
    g.native = g.package.loaded.native
    g.native.records[1] = record(b"old")
    game.run('round()')
    assert game.eval('#sent') == 0
    g.native.records[1] = record(b"new")
    game.run('round() round()')
    assert game.eval('#sent') == 1
    assert game.eval('sent[1]').startswith("sigset|i-5|")
    assert bytes.fromhex(game.eval('sent[1]').split("|")[2]) == b"new"


def test_a_block_from_the_other_game_is_set_and_not_sent_back(game):
    game.run(SETUP)
    g = game.lua.globals()
    g.native = g.package.loaded.native
    g.native.records[1] = record(b"old")
    game.run('round()')
    # Set from player 2; this game then writes that block itself.
    game.run('sig.handle({ "sigset", "i-5", "' + b"theirs".hex() + '", from = 2 })')
    assert game.eval('#package.loaded.native.applied') == 1
    assert raw(game.eval('sig.propsOf(package.loaded.native.applied[1])')) == b"theirs"
    assert game.eval('chip.programs') == 1
    g.native.records[1] = record(b"theirs")
    game.run('round() round()')
    assert game.eval('#sent') == 0


SENSORS = '''
outs = {}
sensor = { CurrentValue = { Type = 3, Scalar = 10, Vector = { X = 0, Y = 0, Z = 0 } }, OutputSocket = "sock" }
function sensor:IsValid() return true end
function sensor:GetReadingKey() return "WindDirection" end
sensor.ModuleComponent = {
    SetSignalOutputFloat = function(self, sock, key, v) outs[#outs + 1] = sock .. "|" .. key .. "|" .. v end,
    SetSignalOutputBool = function() end, SetSignalOutputVector = function() end,
}
package.loaded.native.all = function(cls) if cls == "VoyageModuleSignalSensorActor" then return { sensor } end return {} end
package.loaded.power = { keyOf = function() return "i-9" end, resolveKey = function(k) if k == "i-9" then return sensor end end }
net.HOST = 1
clock = 100
os.clock = function() return clock end
'''


def test_the_host_sends_changed_readings_and_all_now_and_then(game):
    game.run(SETUP + SENSORS)
    game.run('sig.tick()')
    assert game.eval('sent[1]') == "sensv|i-9,3,10.0000,0.000,0.000,0.000"
    game.run('clock = 100.5 sig.tick()')
    assert game.eval('#sent') == 1  # unchanged: nothing
    game.run('clock = 101 sensor.CurrentValue.Scalar = 12.5 sig.tick()')
    assert game.eval('sent[2]') == "sensv|i-9,3,12.5000,0.000,0.000,0.000"
    game.run('clock = 106 sig.tick()')
    assert game.eval('#sent') == 3  # every reading again after SENSOR_FULL


def test_a_guest_takes_the_hosts_reading_and_puts_it_back_when_its_game_samples(game):
    game.run(SETUP + SENSORS + 'net.me = 2')
    game.run('sig.handle({ "sensv", "i-9,3,182.5000,0,0,0", from = 1 }) sig.tick()')
    assert game.eval('sensor.CurrentValue.Scalar') == 182.5
    assert game.eval('outs[1]') == "sock|WindDirection|182.5"
    # The guest's game samples its own: put back in the next tick.
    game.run('sensor.CurrentValue.Scalar = 151.2 clock = 100.1 sig.tick()')
    assert game.eval('sensor.CurrentValue.Scalar') == 182.5
    assert game.eval('#outs') == 2
    # Unchanged: nothing written.
    game.run('clock = 100.2 sig.tick()')
    assert game.eval('#outs') == 2


def test_a_guest_measures_for_itself_when_the_host_stops_naming_a_sensor(game):
    game.run(SETUP + SENSORS + 'net.me = 2')
    game.run('sig.handle({ "sensv", "i-9,3,182.5000,0,0,0", from = 1 }) sig.tick()')
    game.run('clock = 104 sensor.CurrentValue.Scalar = 151.2 sig.tick()')
    assert game.eval('sensor.CurrentValue.Scalar') == 151.2


def test_readings_from_a_guest_are_not_taken(game):
    game.run(SETUP + SENSORS + 'net.me = 2')
    game.run('sig.handle({ "sensv", "i-9,3,1.0000,0,0,0", from = 3 }) sig.tick()')
    assert game.eval('sensor.CurrentValue.Scalar') == 10


def tag(prop, typ, value, flags=0):
    """One property in the game's tagged layout: name, type tree, size, flags, value."""
    return name(prop) + name(typ) + struct.pack("<i", 0) + struct.pack("<i", len(value)) + bytes([flags]) + value


def block(*tags):
    return b"\0" + b"".join(tags) + name("None") + b"\0\0\0\0"


def test_a_block_is_read_at_its_properties_and_the_state_left_out(game):
    game.run(SETUP)
    g = game.lua.globals()
    # A struct's type tree has nodes under it.
    struct_tag = (name("Program") + name("StructProperty") + struct.pack("<i", 1) + name("VoyageChipProgram")
                  + struct.pack("<i", 1) + name("/Script/Voyage") + struct.pack("<i", 0)
                  + struct.pack("<i", 3) + b"\0" + b"abc")
    g.B = block(struct_tag, tag("Runtime", "IntProperty", b"\1\0\0\0"), tag("bPaused", "BoolProperty", b"", 0x10))
    assert game.eval('#sig.tagsOf(B).list') == 3
    assert game.eval('sig.tagsOf(B).list[2][1]') == "Runtime"
    g.S = game.eval('(sig.settingsOf(B))')
    assert raw(g.S) == block(struct_tag, tag("bPaused", "BoolProperty", b"", 0x10))
    assert game.eval('sig.tagsOf(S) ~= nil')
    # Not this layout: the whole block.
    assert raw(game.eval('(sig.settingsOf("plain bytes"))')) == b"plain bytes"


def test_a_running_module_is_not_sent_and_a_setting_is_with_its_name(game):
    game.run(SETUP)
    g = game.lua.globals()
    g.native = g.package.loaded.native
    def chip(op, runtime):
        return record(block(tag("Operation", "ByteProperty", bytes([op])), tag("Runtime", "IntProperty", struct.pack("<i", runtime))))
    g.native.records[1] = chip(1, 0)
    game.run('round()')
    g.native.records[1] = chip(1, 7)  # it runs: only its state moved
    game.run('round() round()')
    assert game.eval('#sent') == 0
    g.native.records[1] = chip(2, 9)  # a player set another operation
    game.run('round() round()')
    assert game.eval('#sent') == 1
    sent = bytes.fromhex(game.eval('sent[1]').split("|")[2])
    assert sent == block(tag("Operation", "ByteProperty", bytes([2])))
    g.A, g.B = chip(1, 0), chip(3, 0)
    assert game.eval('sig.changedIn(sig.propsOf(A), sig.propsOf(B))') == "Operation"
