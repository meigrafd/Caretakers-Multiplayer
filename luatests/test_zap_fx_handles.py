"""zap.lua: the held weapon's effect components are kept by DLL handle
(native.keep), not looked up by path every frame: a spent effect's path
lookup took about 5 ms, 33 of them every frame (169 ms, 2026-12-14)."""

SETUP = '''
clock = 10
sent, pathLooks = {}, 0
package.preload.UEHelpers = function() return {} end
package.loaded.gear = { weaponPaths = { "/W.W" } }
objs, nextH = {}, 0
CoopNativeHold = function(addr) nextH = nextH + 1 objs[nextH] = addr return nextH end
CoopNativeAlive = function(h) return objs[h] ~= nil and byAddr[objs[h]] ~= nil end
CoopNativeObject = function(h) return objs[h] and byAddr[objs[h]] end
CoopNativeDrop = function(h) objs[h] = nil end
CoopNativeSet = function() return true end
byAddr = {}
function effect(addr)
    local c = { addr = addr }
    function c:IsValid() return byAddr[self.addr] ~= nil end
    function c:GetAddress() return self.addr end
    function c:GetFullName() return "NiagaraComponent /W.W:Fx" .. self.addr end
    function c:GetFName() local a = self.addr return { ToString = function() return "Fx" .. a end } end
    function c:IsActive() return false end
    function c:IsVisible() return false end
    byAddr[addr] = c
    return c
end
comps = { effect(1), effect(2) }
weapon = { IsValid = function() return true end, GetAddress = function() return 5 end }
weapon.RootComponent = { GetAttachSocketName = function() return { ToString = function() return "hand_r" end } end }
function weapon:GetClass() return { GetFName = function() return { ToString = function() return "BP_Equipment_DismantleTool_C" end } end } end
function weapon:K2_GetComponentsByClass(cls)
    if cls and cls.path == "/Script/Niagara.NiagaraComponent" then
        local t = {}
        for _, c in ipairs(comps) do if byAddr[c.addr] then t[#t + 1] = c end end
        return t
    end
    return {}
end
StaticFindObject = function(path)
    if path == "/W.W" then return weapon end
    if path:find("Fx") then pathLooks = pathLooks + 1 end
    return { IsValid = function() return true end, GetAddress = function() return 900 end, path = path }
end
FName = function(s) return s end
local fakeNet = {}
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
fakeNet.sendSure = fakeNet.send
package.loaded.native = nil
zap = require("zap")
zap.init(fakeNet, function() end, function() return {} end, function() return clock end)
'''


def test_effects_are_kept_by_handle_not_path(game):
    game.run(SETUP)
    for i in range(30):
        game.run(f'clock = 10 + {i} * 0.05 zap.frame()')
    assert game.eval('pathLooks') == 0
    assert game.eval('zap.parts.fxComps') == 2


def test_a_spent_effect_is_let_go(game):
    game.run(SETUP)
    game.run('zap.frame() byAddr[1] = nil clock = 11 zap.frame()')
    assert game.eval('zap.parts.fxComps') == 1
    assert game.eval('objs[1]') is None
    assert game.eval('pathLooks') == 0
