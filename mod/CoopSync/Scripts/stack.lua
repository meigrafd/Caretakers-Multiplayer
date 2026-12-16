-- What lies on what: pallets and the crates on them (user 2026-12-15).
--
-- A pallet's mesh carries the game's component tag "WeldBase": what is put on it
-- is welded to it, and lifting the pallet takes the load along. Two things of
-- ours broke that:
--   * The mod fastened a crate to the hull also where it stood on a pallet
--     (M.under says which pallet).
--   * A welded piece with the actor tag "WeldChain" lets go of every piece on it
--     that has the tag too, the moment it is lifted (game file, 614ad30). A
--     pallet gets the tag when it is welded to a deck, from the game (the hull is
--     a WeldBase) and from the mod's own welds. Without it the pallet still comes
--     off (that is "Detachable"), and its load stays on. So a piece that is
--     itself a WeldBase never keeps the tag (M.freeChain).
local alive = require("alive")
local native = require("native")
local log = require("log")
local M = {}

M.BASE, M.CHAIN = "WeldBase", "WeldChain"
-- The loose pieces that are a WeldBase (looked at in the game 2026-12-15).
M.CLASSES = { "BP_Donk_Pallet_New_C" }
M.PERSIST = "/Script/Voyage.VoyagePersistentActorComponent"
local KSL = "/Script/Engine.Default__KismetSystemLibrary"

function M.isBase(comp)
    if not alive.of(comp) then return false end
    local ok, has = pcall(function() return comp:ComponentHasTag(FName(M.BASE)) end)
    return ok and has == true
end

-- The component right under a piece, the piece itself left out, at most depth
-- below its origin. From a little above the origin: a crate's origin is its
-- bottom, which touches what it stands on.
M.ABOVE = 10
function M.touching(comp, depth)
    local ok, c = pcall(function()
        local owner, l = comp:GetOwner(), comp:K2_GetComponentLocation()
        local col, o = { R = 0, G = 0, B = 0, A = 0 }, {}
        local hit = StaticFindObject(KSL):LineTraceSingle(owner, { X = l.X, Y = l.Y, Z = l.Z + M.ABOVE },
            { X = l.X, Y = l.Y, Z = l.Z - depth }, 0, false, { owner }, 0, o, true, col, col, 0)
        return hit == true and (o.OutHit or o).Component:get() or nil
    end)
    return ok and alive.of(c) and c or nil
end

-- Is this component a pallet's? A part of a boat or building is a WeldBase too:
-- only the root of a saved piece of its own counts.
function M.isPallet(c)
    if not M.isBase(c) then return false end
    local ok, yes = pcall(function()
        local owner = c:GetOwner()
        local r = alive.of(owner) and owner.RootComponent
        return alive.of(r) and r:GetAddress() == c:GetAddress() and not require("boat").isBoat(owner)
            and alive.of(owner:GetComponentByClass(StaticFindObject(M.PERSIST)))
    end)
    return ok and yes == true
end

-- The pallet a piece stands on (its root component), or nil.
function M.under(comp, depth)
    local c = M.touching(comp, depth)
    return c and M.isPallet(c) and c or nil
end

-- The actor that carries a component in the end: the boat under a pallet.
function M.carrier(comp)
    local owner = comp:GetOwner()
    for _ = 1, 5 do
        local up = alive.of(owner) and owner:GetAttachParentActor()
        if not alive.of(up) then break end
        owner = up
    end
    return owner
end

-- Takes WeldChain off a piece that is a WeldBase itself. True when it was there.
function M.freeChain(actor)
    if not actor:ActorHasTag(FName(M.CHAIN)) or not M.isBase(actor.RootComponent) then return false end
    local keep = {}
    actor.Tags:ForEach(function(_, e)
        local n = e:get():ToString()
        if n ~= M.CHAIN then keep[#keep + 1] = n end
    end)
    actor.Tags:Empty()
    for i, n in ipairs(keep) do actor.Tags[i] = FName(n) end
    return true
end

-- The game welds pallets without the mod seeing it (a loaded world, one that
-- slid into place later). One pallet per props tick, from the DLL's live list:
-- all of a world's 40 in two seconds, for two calls a tick. Without the DLL the
-- list is a walk over all objects: then all at once, every PLAIN_EVERY s.
M.PLAIN_EVERY = 5
local at, plainAt = 0, -100
local function look(a)
    local ok, done = pcall(function() return alive.of(a) and M.freeChain(a) end)
    if ok and done and log.debugOn then log.debug("pallet %s keeps its load when lifted", a:GetFName():ToString()) end
end
function M.sweep(now)
    for _, cls in ipairs(M.CLASSES) do
        if native.liveOn then
            local list = native.all(cls, 0x30)
            if #list > 0 then
                at = at % #list + 1
                look(list[at])
            end
        elseif now - plainAt >= M.PLAIN_EVERY then
            plainAt = now
            for _, a in ipairs(native.all(cls, 0x30)) do look(a) end
        end
    end
end

-- A carried pallet's load has its own collision: shoved through a boat by the
-- carrier's poses it pushes the hull, like the pallet would. Off while carried,
-- back on afterwards, only for the pieces that had it. address -> path.
local quiet = {}
function M.quiet(owner, on)
    if not on and next(quiet) == nil then return end
    local list = {}
    if not pcall(function() owner:GetAttachedActors(list, true, true) end) then return end
    for _, e in ipairs(list) do
        pcall(function()
            local a = e.get and e:get() or e
            if not alive.of(a) then return end
            local addr = a:GetAddress()
            if on then
                if a:GetActorEnableCollision() then
                    quiet[addr] = a:GetFullName()
                    a:SetActorEnableCollision(false)
                end
            elseif quiet[addr] then
                local mine = quiet[addr] == a:GetFullName()
                quiet[addr] = nil
                if mine then a:SetActorEnableCollision(true) end
            end
        end)
    end
end

function M.reset() at, plainAt, quiet = 0, -100, {} end

return M
