"""Signal modules' settings (sigsync.lua): the module's own saved properties,
the last ByteData of its save record, go over whole and are put into the
other games' module; a block set from another game is not sent back
(user 2026-12-17: a chip's program set at the host stayed old at the guests)."""
import struct

SETUP = '''
clock = 100
os.clock = function() return clock end
FName = function(n) return n end
local function name(s) return string.pack("<i4", #s + 1) .. s .. "\\0" end
-- A property in the game's tagged layout; values: a number (an int32), or bytes.
function tag(n, v, ty) v = type(v) == "number" and string.pack("<i4", v) or v
    return name(n) .. name(ty or "IntProperty") .. string.pack("<i4i4B", 0, #v, 0) .. v end
function address(n, v) return tag(n, string.pack("<i8", v), "UInt64Property") end

-- A module: its saved properties by name, in order.
local nextAddr = 1000
function module(key, order, props, iface)
    nextAddr = nextAddr + 1
    local m = { key = key, order = order, props = props, iface = iface, told = {}, alive = true, addr = nextAddr, moduleAddress = 0 }
    function m:IsValid() return self.alive end
    function m:GetAddress() return self.addr end
    function m:GetClass() return { GetFName = function() return { ToString = function() return "Cls" .. key end } end } end
    function m:GetComponentByClass() return { IsValid = function() return true end, owner = self } end
    function m:OnPropertyChanged(n) self.told[#self.told + 1] = n if self.onTold then self:onTold(n) end end
    m.mc = { GetOwner = function() return m end, GetFName = function() return { ToString = function() return "Mod" end } end }
    setmetatable(m.mc, { __index = function(_, k) if k == "ModuleAddressCached" then return m.moduleAddress end end })
    function m:K2_GetComponentsByClass() return { self.mc } end
    m.part = { alive = true, dialog = true }
    function m.part:GetAddress() return m.addr + 500000 end
    function m.part:GetOwner() return m end
    m.part.DialogWidget = { IsValid = function() return m.part.dialog end }
    return m
end
function bytes(m)
    local b = "\\0"
    for _, n in ipairs(m.order) do
        local v = m.props[n]
        b = b .. (n:find("ModuleAddress") and address(n, v) or tag(n, v))
    end
    return b .. "\\5\\0\\0\\0None\\0\\0\\0\\0\\0"
end

parts, made, modules, records, liveParts = {}, {}, {}, 0, nil
comps = { [1] = "VoyageModuleComponent" }
ignored, kept, dropped = {}, {}, {}
local function differ(k)
    local out = {}
    for _, n in ipairs(k.m.order) do
        if not ignored[n] and k.was[n] ~= k.m.props[n] then out[#out + 1] = n k.was[n] = k.m.props[n] end
    end
    return table.concat(out, ";")
end
package.loaded.native = {
    persistOn = true, LIVE_BANNED = 0x30,
    first = function() return { IsValid = function() return true end } end,
    hold = function(o) return { o = o } end,
    held = function(k) return k and k.o.alive and k.o or nil end,
    heldFields = function() return function(t) return t end end,
    follow = function(cls) return cls == "InteractiveObjectComponent" and {} or nil end,
    made = function() local l = made made = {} return l end,
    liveSet = function() return liveParts end,
    all = function(cls)
        if cls == "InteractiveObjectComponent" then return parts end
        if cls == "VoyageModuleComponent" then local l = {} for _, m in pairs(modules) do l[#l + 1] = m.mc end return l end
        return {}
    end,
    saveBytes = function(_, comp) records = records + 1 return require("sigsync").recordOf(bytes(comp.owner)) end,
    applyProps = function(_, m, rec)
        local s = require("sigsync")
        local b = s.propsOf(rec)
        for _, e in ipairs(s.tagsOf(b).list) do
            local v = b:sub(e[2], e[3])
            m.props[e[1]] = e[1]:find("ModuleAddress") and string.unpack("<i8", v, #v - 7) or string.unpack("<i4", v, #v - 3)
        end
        return true
    end,
    settings = {
        ignore = function(names) ignored = names end,
        watch = function(m, t)
            local was, n = {}, 0
            for _, p in ipairs(m.order) do if not ignored[p] then n = n + 1 was[p] = m.props[p] end end
            if n > 0 then kept[t] = { m = m, was = was } end
            return n
        end,
        look = function(t) local k = kept[t] if not k or not k.m.alive then kept[t] = nil return nil end return differ(k) end,
        scan = function()
            local out, n = {}, 0
            for t, k in pairs(kept) do
                if not k.m.alive then kept[t] = nil out[n + 1], n = t, n + 2
                else local d = differ(k) if d ~= "" then out[n + 1], out[n + 2], n = t, d, n + 2 end end
            end
            return table.unpack(out, 1, n)
        end,
        drop = function(t) kept[t] = nil dropped[#dropped + 1] = t end,
    },
}
StaticFindObject = function(path)
    return { IsValid = function() return true end, DoesImplementInterface = function(_, m) return m.iface end }
end
package.loaded.power = {
    keyOf = function(m) return m.key end,
    resolveKey = function(k) local m = modules[k] return m and m.alive and not m.hidden and m or nil end,
}
pass = 1
package.loaded.props = { passNo = function() return pass end }
sent, store = {}, {}
net = { me = 1, HOST = 1, stateValue = function(kind, key) return store[key] end,
    send = function(kind, key, h, refs)
        sent[#sent + 1] = table.concat({ kind, key, h, refs }, "|")
        if kind == "sigset" then store[key] = refs and h .. "|" .. refs or h end
    end }
sig = require("sigsync")
sig.init(net, function() end, function() end)
sig.reset()
function add(m) modules[m.key] = m parts[#parts + 1] = m.part return m end
function build(m) modules[m.key] = m made[#made + 1] = m.part return m end
-- The world stands: everything in it found and past its settling.
function settled() for _ = 1, 3 do sig.tick() end clock = clock + 6 for _ = 1, 5 do sig.tick() end end
function round() clock = clock + 0.5 sig.tick() sig.tick() end
-- A block for a module of this key, as another game sends it.
function blockOf(order, props) return require("placed").hex(bytes({ order = order, props = props })) end
function set(key, h, refs) store[key] = refs and h .. "|" .. refs or h sig.handle({ "sigset", "4530", key, h, refs, from = 2 }) end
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


def test_a_change_is_sent_once_with_the_settings_only(game):
    game.run(SETUP + 'm = add(module("i-5", { "Operation", "Timer" }, { Operation = 1, Timer = 0 })) settled()')
    assert game.eval('#sent') == 0 and game.eval('records') == 0  # nothing written while nothing changes
    game.run('m.props.Timer = 7 round()')  # it runs: its state only
    assert game.eval('#sent') == 0
    game.run('m.props.Operation = 2 round() round()')
    assert game.eval('#sent') == 1
    assert game.eval('sent[1] == "sigset|i-5|" .. blockOf({ "Operation" }, { Operation = 2 })')
    assert game.eval('records') == 1


def test_only_what_opens_a_dialog_is_watched(game):
    game.run(SETUP + """m = add(module("i-5", { "Fuel" }, { Fuel = 1 })) m.part.dialog = false
        settled() m.props.Fuel = 2 round()""")
    assert game.eval('#sent') == 0 and game.eval('next(kept)') is None


def test_a_module_far_away_and_one_built_later_are_seen(game):
    # There was a reach of 8 m around the player and a list of classes.
    game.run(SETUP + 'settled() m = build(module("i-6", { "Channel" }, { Channel = 0 })) settled()')
    game.run('m.props.Channel = 7 round()')
    assert game.eval('#sent') == 1


def test_what_the_game_loads_into_a_new_module_is_not_a_players_change(game):
    game.run(SETUP + 'settled() m = build(module("i-6", { "Channel" }, { Channel = 0 })) sig.tick()')
    game.run('m.props.Channel = 3 round() settled()')  # restored from the save a moment later
    assert game.eval('#sent') == 0
    game.run('m.props.Channel = 4 round()')
    assert game.eval('#sent') == 1


def test_a_module_found_twice_is_not_started_over(game):
    # Made while the world's list is walked: in both.
    game.run(SETUP + 'm = add(module("i-5", { "Operation" }, { Operation = 1 })) made[1] = m.part sig.tick()')
    assert game.eval('#dropped') == 0


def test_a_slider_being_dragged_is_sent_a_few_times_a_second(game):
    game.run(SETUP + 'm = add(module("i-5", { "Volume" }, { Volume = 0 })) settled()')
    game.run('for i = 1, 100 do clock = clock + 0.01 m.props.Volume = i sig.tick() end clock = clock + 1 sig.tick()')
    assert 3 <= game.eval('#sent') <= 5
    assert game.eval('sent[#sent] == "sigset|i-5|" .. blockOf({ "Volume" }, { Volume = 100 })')  # the last one counts


def test_a_property_that_never_rests_is_learned_as_state(game):
    game.run(SETUP + 'm = add(module("i-5", { "New", "Operation" }, { New = 0, Operation = 1 })) settled()')
    game.run('for i = 1, 400 do clock = clock + 0.31 m.props.New = i sig.tick() end')
    assert game.eval('#sent') == game.eval('sig.CFG.LEARN.SENDS')
    game.run('sent = {} m.props.Operation = 2 round()')
    assert game.eval('#sent') == 1
    assert game.eval('sent[1] == "sigset|i-5|" .. blockOf({ "Operation" }, { Operation = 2 })')


def test_a_block_from_the_other_game_is_set_told_and_not_sent_back(game):
    # Told: without it a logic gate kept its old operation where the work is done.
    game.run(SETUP + """m = add(module("i-5", { "Operation", "Hysteresis", "Timer" }, { Operation = 1, Hysteresis = 4, Timer = 9 }, true)) settled()
        m.onTold = function(self) self.props.Hysteresis = 5 end
        set("i-5", blockOf({ "Operation", "Hysteresis" }, { Operation = 3, Hysteresis = 4 })) round() round()""")
    assert game.eval('m.props.Operation') == 3 and game.eval('m.props.Timer') == 9
    assert game.eval('table.concat(m.told, " ")') == "Operation"
    assert game.eval('#sent') == 0  # what the module changed in answer is not a player's either


def test_a_module_without_the_games_interface_is_not_told(game):
    game.run(SETUP + 'm = add(module("i-5", { "Program" }, { Program = 1 }, false)) settled()')
    game.run('set("i-5", blockOf({ "Program" }, { Program = 2 }))')
    assert game.eval('m.props.Program') == 2 and game.eval('#m.told') == 0


def test_settings_of_a_module_not_loaded_here_are_put_in_when_it_comes(game):
    game.run(SETUP + 'settled() set("i-7", blockOf({ "Channel" }, { Channel = 9 }))')
    game.run('m = build(module("i-7", { "Channel" }, { Channel = 2 }, true)) settled()')
    assert game.eval('m.props.Channel') == 9 and game.eval('m.told[1]') == "Channel"
    assert game.eval('#sent') == 0


def test_settings_of_a_module_whose_id_is_found_later_are_put_in_then(game):
    game.run(SETUP + 'm = add(module("i-7", { "Channel" }, { Channel = 2 })) settled() m.hidden = true')
    game.run('set("i-7", blockOf({ "Channel" }, { Channel = 9 })) round()')
    assert game.eval('m.props.Channel') == 2
    game.run('m.hidden = false round()')       # no pass yet: not looked for
    assert game.eval('m.props.Channel') == 2
    game.run('pass = 2 round()')
    assert game.eval('m.props.Channel') == 9


def test_an_address_becomes_the_other_games_number_of_the_same_module(game):
    # Built in this session: every game gave the module a number of its own.
    game.run(SETUP + """p = add(module("i-5", { "Operation", "SourceModuleAddress" }, { Operation = 1, SourceModuleAddress = 0 }))
        s = add(module("i-9", { "ReadingIndex" }, { ReadingIndex = 0 })) s.moduleAddress = -9223372025613338799
        settled() p.props.SourceModuleAddress = s.moduleAddress round()""")
    hexed = struct.pack("<q", -9223372025613338799).hex()
    assert game.eval('sent[1]').endswith(f"|{hexed}=i-9#Mod")
    # The same line in a game where that module has another number.
    game.run('''local _, _, h, refs = sent[1]:find("^sigset|i%-5|(%x+)|(.*)$")
        s.moduleAddress, p.props.SourceModuleAddress = 4242424242, 0
        clock = clock + 1 sig.tick() sent = {}
        set("i-5", h, refs) round()''')
    assert game.eval('p.props.SourceModuleAddress') == 4242424242
    assert game.eval('#sent') == 0


def test_an_address_of_a_module_not_here_yet_is_put_right_later(game):
    game.run(SETUP + """p = add(module("i-5", { "SourceModuleAddress" }, { SourceModuleAddress = 0 }))
        s = add(module("i-9", { "ReadingIndex" }, { ReadingIndex = 0 })) s.moduleAddress = 777 s.hidden = true settled()
        set("i-5", blockOf({ "SourceModuleAddress" }, { SourceModuleAddress = 555 }), require("placed").hex(string.pack("<i8", 555)) .. "=i-9#Mod")""")
    assert game.eval('p.props.SourceModuleAddress') == 555
    game.run('s.hidden = false pass = 2 round()')
    assert game.eval('p.props.SourceModuleAddress') == 777


def test_a_dead_module_is_let_go_and_its_address_used_anew(game):
    game.run(SETUP + 'm = add(module("i-5", { "Operation" }, { Operation = 1 })) settled() m.alive = false round()')
    game.run('n = module("i-6", { "Operation" }, { Operation = 1 }) n.addr = m.addr build(n) settled() n.props.Operation = 2 round()')
    assert game.eval('#sent') == 1 and game.eval('sent[1]').startswith("sigset|i-6|")


SENSORS = '''
outs = {}
sensor = { CurrentValue = { Type = 3, Scalar = 10, Vector = { X = 0, Y = 0, Z = 0 } }, OutputSocket = "sock" }
function sensor:IsValid() return true end
function sensor:GetReadingKey() return "WindDirection" end
sensor.ModuleComponent = {
    SetSignalOutputFloat = function(self, sock, key, v) outs[#outs + 1] = sock .. "|" .. key .. "|" .. v end,
    SetSignalOutputBool = function() end, SetSignalOutputVector = function() end,
}
parts = {}
local all = package.loaded.native.all
package.loaded.native.all = function(cls) if cls == "VoyageModuleSignalSensorActor" then return { sensor } end return all(cls) end
package.loaded.power = { keyOf = function() return "i-9" end, resolveKey = function(k) if k == "i-9" then return sensor end end }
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
    game.run('sig.handle({ "sensv", "77", "i-9,3,182.5000,0,0,0", from = 1 }) sig.tick()')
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
    game.run('sig.handle({ "sensv", "77", "i-9,3,182.5000,0,0,0", from = 1 }) sig.tick()')
    game.run('clock = 104 sensor.CurrentValue.Scalar = 151.2 sig.tick()')
    assert game.eval('sensor.CurrentValue.Scalar') == 151.2


def test_readings_from_a_guest_are_not_taken(game):
    game.run(SETUP + SENSORS + 'net.me = 2')
    game.run('sig.handle({ "sensv", "78", "i-9,3,1.0000,0,0,0", from = 3 }) sig.tick()')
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
