"""native.lua: the DLL paths that must agree with the game (find by path with
CoopNativeFind and its checks), the hooks the game's calls are heard through
(actor ends, function calls) and the spawn. Fake CoopNative* functions and
StaticFindObject here; the DLL itself is tested in native/test."""

SETUP = '''
world, byAddr, looks = {}, {}, {}
nextH, held = 0, {}
CoopNativeSet = function() return true end
CoopNativeHold = function(addr) nextH = nextH + 1 held[nextH] = addr return nextH end
CoopNativeAlive = function(h) local a = held[h] return a ~= nil and byAddr[a] ~= nil end
CoopNativeObject = function(h) local a = held[h] return a and byAddr[a] end
CoopNativeDrop = function(h) held[h] = nil end
dll = {}
dllCalls = 0
CoopNativeFind = function(p) dllCalls = dllCalls + 1 return dll[p] end
function make(path, addr, name)
    local o = { addr = addr, name = name or 1 }
    function o:IsValid() return byAddr[self.addr] == self end
    function o:GetAddress() return self.addr end
    function o:GetFName() local n = self.name return { GetComparisonIndex = function() return n end } end
    world[path], byAddr[addr] = o, o
    return o
end
hookCalls = 0
CoopNativeHooks = function() hookCalls = hookCalls + 1 return true end
traced = nil
CoopNativeTrace = function(n) traced = n end
watched, unwatched = {}, {}
CoopNativeWatchEnd = function(addr, tag) watched[tag] = addr return true end
CoopNativeUnwatchEnd = function(addr) unwatched[#unwatched + 1] = addr end
ended = {}
CoopNativeEnded = function()
    if #ended == 0 then return end
    local e = table.remove(ended, 1)
    return e[1], e[2], e[3]
end
fnq = {}
CoopNativeFnEvents = function()
    if #fnq == 0 then return 0 end
    local e = table.remove(fnq, 1)
    return e[1], e[2], e[3]
end
hookFns = {}
CoopNativeHookFn = function(addr, id) hookFns[#hookFns + 1] = addr return true end
spawnCalls = {}
CoopNativeSpawn = function(...) spawnCalls[#spawnCalls + 1] = table.pack(...) return "made" end
StaticFindObject = function(a, b, c)
    if b ~= nil or c ~= nil then looks.long = (looks.long or 0) + 1 return "long" end
    looks[a] = (looks[a] or 0) + 1
    return world[a]
end
package.loaded.native = nil
native = require("native")
'''


def test_a_path_the_dll_finds_is_answered_and_the_game_only_checks(game):
    # The DLL found the path: its answer comes back, and the game is asked
    # only for the first check (CHECK_FIRST answers); after that the handle
    # answers it and the game is not asked again.
    game.run(SETUP)
    game.run('''
        a = make("/P.A", 100)
        fake = { GetAddress = function(self) return a:GetAddress() end,
                 IsValid = function(self) return true end,
                 GetFName = function(self) return { GetComparisonIndex = function() return 1 end } end }
        dll["/P.A"] = fake
        r1 = native.find("/P.A")
    ''')
    assert game.eval('r1 == fake') is True
    assert game.eval('looks["/P.A"]') == 1
    game.run('r2 = native.find("/P.A")')
    assert game.eval('r2 == a') is True
    assert game.eval('looks["/P.A"]') == 1


def test_missing_paths_are_asked_of_the_game_only_for_the_first_checks(game):
    # Paths not in the DLL cost nothing there; the game is checked only for
    # the first CHECK_FIRST of them (and every CHECK_EVERY-th after that),
    # so 5 misses with CHECK_FIRST = 2 and CHECK_EVERY = 1000 ask twice.
    game.run(SETUP)
    game.run('native.FAST.CHECK_FIRST = 2 native.FAST.CHECK_EVERY = 1000 for i = 1, 5 do native.find("/P.M" .. i) end')
    assert [game.eval(f'looks["/P.M{i}"]') for i in range(1, 6)] == [1, 1, None, None, None]
    assert game.eval('native.find("/P.M9")') is None


def test_a_dll_miss_on_a_path_the_game_has_is_taken_as_loading(game):
    # The game has it, the DLL not yet (an asset being loaded): the game's
    # object is returned and the DLL stays on (user 2026-12-17: off for the
    # session after one such material, every missing path cost 20 ms).
    game.run(SETUP)
    game.run('make("/P.B", 200) r = native.find("/P.B")')
    assert game.eval('r == world["/P.B"]') is True
    assert game.eval('native.fast') is True
    game.run('native.find("/P.C")')
    assert game.eval('dllCalls') == 2


def test_what_is_still_being_loaded_is_not_there_yet(game):
    # A class whose functions were not in yet was given out by the game's lookup
    # when the DLL held it back: an actor made of it crashed the guest
    # (2026-12-19). Neither way gives it out, and the DLL's word is enough.
    game.run(SETUP)
    game.run('''
        a = make("/P.C_C", 600) internal = 0x08000000
        function a:HasAnyInternalFlags(f) return internal & f ~= 0 end
        local find = CoopNativeFind
        CoopNativeFind = function(p) if internal ~= 0 then return nil, true end return find(p) end
        dll["/P.C_C"] = a
        r1 = native.find("/P.C_C")
    ''')
    assert game.eval('r1') is None and game.eval('looks["/P.C_C"]') is None
    # Not seen by the DLL, or the DLL off: the game's answer is looked at too.
    game.run('CoopNativeFind = function() return nil end r2 = native.find("/P.C_C")')
    assert game.eval('r2') is None and game.eval('native.fast') is True
    game.run('native.fast = false r3 = native.find("/P.C_C")')
    assert game.eval('r3') is None
    game.run('internal = 0x100000 r4 = native.find("/P.C_C")')
    assert game.eval('r4 == a') is True


def test_a_path_only_the_dll_has_is_taken_as_loading(game):
    # In the tables, not given out by the game yet (a map cell streaming in,
    # user 2026-12-18; a class just loading, test copies 2026-12-19): not
    # there, and the DLL stays on. Once loaded it is found.
    game.run(SETUP)
    game.run('''
        native.FAST.CHECK_FIRST = 2
        a = make("/P.L", 400) dll["/P.L"] = a world["/P.L"] = nil
        r = native.find("/P.L")''')
    assert game.eval('r') is None and game.eval('native.fast') is True
    game.run('world["/P.L"] = a r = native.find("/P.L")')
    assert game.eval('r == a') is True


def test_another_object_at_the_path_turns_the_dll_off(game):
    game.run(SETUP)
    game.run('a = make("/P.X", 500) b = make("/P.Y", 501) dll["/P.X"] = b r = native.find("/P.X")')
    assert game.eval('r == a') is True and game.eval('native.fast') is False


def test_many_paths_the_dll_misses_give_up_on_it(game):
    # More than LATE_MAX such paths is no loading any more: fast goes false,
    # the log names the path, later lookups ask the game only.
    game.run(SETUP)
    game.run('''
        native.FAST.LATE_MAX = 2
        errors = {}
        log = require("log")
        log.sink = function(level, fmt, ...) errors[#errors + 1] = tostring(level) .. ": " .. string.format(fmt, ...) end
        for i = 1, 3 do make("/P.B" .. i, 200 + i) native.find("/P.B" .. i) end
    ''')
    assert game.eval('native.fast') is False
    errs = [e for e in game.eval('errors').values() if e.startswith("error")]
    assert len(errs) == 1 and "/P.B3" in errs[0]
    game.run('native.find("/P.C")')
    assert game.eval('dllCalls') == 3
    assert game.eval('looks["/P.C"]') == 1


def test_a_dll_false_sends_the_lookup_to_the_game(game):
    # The DLL saying "false" is not a wrong answer but "I cannot answer":
    # the lookup goes to the game as before, and the DLL stays trusted.
    game.run(SETUP)
    game.run('a = make("/P.D", 300) dll["/P.D"] = false r = native.find("/P.D")')
    assert game.eval('r == a') is True
    assert game.eval('looks["/P.D"]') == 1
    assert game.eval('native.fast') is True


def test_an_actor_end_reaches_its_handler_once_at_the_pump(game):
    # With the DLL's hooks the game tells the actor's end: the pump hands it
    # to the handler once (reason and text), and a second pump has nothing.
    game.run(SETUP)
    game.run('''
        a = make("/P.A", 500)
        got = {}
        tag = native.watchEnd(a, function(reason, text) got[#got + 1] = { reason, text } end)
        ended[1] = { tag, 0, "text" }
        native.pump()
    ''')
    assert game.eval('tag') == 1
    assert game.eval('traced') == 1
    assert game.eval('#got') == 1
    assert game.eval('got[1][1]') == 0 and game.eval('got[1][2]') == "text"
    game.run('native.pump()')
    assert game.eval('#got') == 1


def test_unwatchEnd_tells_the_DLL_with_the_actor_address(game):
    # The watch is given up at the DLL by the actor's address, and only once:
    # a second unwatchEnd of the same tag has nothing to do.
    game.run(SETUP)
    game.run('''
        a = make("/P.A", 500)
        tag = native.watchEnd(a, function() end)
        native.unwatchEnd(tag)
        native.unwatchEnd(tag)
    ''')
    assert game.eval('watched[1]') == 500
    assert game.eval('unwatched[1]') == 500
    assert game.eval('#unwatched') == 1


def test_without_the_dlls_hooks_watchEnd_returns_nil(game):
    # No CoopNativeHooks: there is nothing to hear the game's calls with, so
    # no watch is set and nil says so to the caller.
    game.run(SETUP)
    game.run('CoopNativeHooks = nil package.loaded.native = nil native = require("native") a = make("/P.A", 500)')
    assert game.eval('native.watchEnd(a, function() end)') is None


def test_a_hooked_function_call_reaches_its_handler_at_the_pump(game):
    # A hooked function told the DLL it ran: the pump hands the object of the
    # call to the handler, by the id the hook was given.
    game.run(SETUP)
    game.run('''
        f = make("/Fn/X", 700)
        obj = make("/P.O", 800)
        got = {}
        ok = native.onCall("/Fn/X", function(o) got[#got + 1] = o end)
        fnq[1] = { 0, 1, obj }
        native.pump()
    ''')
    assert game.eval('ok') is True
    assert game.eval('hookFns[1]') == 700
    assert game.eval('got[1] == obj') is True


def test_spawn_passes_the_addresses_and_numbers_on_to_the_dll(game):
    # The spawn needs the addresses of GameplayStatics, context and class,
    # the location and rotation numbers and the settings, and gives back what
    # the DLL answered.
    game.run(SETUP)
    game.run('''
        make("/Script/Engine.Default__GameplayStatics", 900)
        ctx = make("/P.Ctx", 100)
        cls = make("/C.Cls", 200)
        r, why = native.spawn(ctx, cls, { X = 1, Y = 2, Z = 3 }, { Pitch = 0, Yaw = 90 }, "Name:u8=3")
    ''')
    assert game.eval('r') == "made" and game.eval('why') is None
    assert game.eval('spawnCalls[1].n') == 10
    assert [game.eval(f'spawnCalls[1][{i}]') for i in range(1, 11)] == [900, 100, 200, 1, 2, 3, 0, 90, 0, "Name:u8=3"]


def test_spawn_without_the_dll_says_why(game):
    # Without CoopNativeSpawn nothing can be made in one step: the caller
    # gets nil and the reason, before any lookup or setting.
    game.run(SETUP)
    game.run('CoopNativeSpawn = nil package.loaded.native = nil native = require("native") make("/Script/Engine.Default__GameplayStatics", 900) ctx = make("/P.Ctx", 100) cls = make("/C.Cls", 200)')
    game.run('r, why = native.spawn(ctx, cls, { X = 1 }, { Y = 2 })')
    assert game.eval('r') is None and game.eval('why') == "no DLL"

def test_names_given_to_a_native_function_are_handed_over_in_order(game):
    game.run(SETUP)
    game.run('''
        make("/S.I:Trigger", 300)
        nameQ, asked = { { 0, 1, "a", "Start", 1, "b", "Stop" }, { 2, 1, "a", "End" } }, 0
        CoopNativeHookName = function(addr, id) hookedAddr = addr return true end
        CoopNativeNameEvents = function()
            asked = asked + 1
            local e = table.remove(nameQ, 1)
            if not e then return 0 end
            return table.unpack(e)
        end
        native.pump()
        before = asked
        got = {}
        ok = native.onName("/S.I:Trigger", function(o, n) got[#got + 1] = o .. n if n == "Stop" then error("one bad handler") end end)
        none = native.onName("/S.I:NotThere", function() end)
        native.pump()
        text = table.concat(got, " ")
    ''')
    assert game.eval("ok") is True and game.eval("none") is False
    assert game.eval("before") == 0                # nothing asked while nothing is wanted
    assert game.eval("hookedAddr") == 300
    assert game.eval("text") == "aStart bStop aEnd"


def test_without_the_dlls_name_hook_nothing_is_told(game):
    game.run(SETUP)
    game.run('CoopNativeHookName = nil make("/S.I:Trigger", 300) ok = native.onName("/S.I:Trigger", function() end) native.pump()')
    assert game.eval("ok") is False
