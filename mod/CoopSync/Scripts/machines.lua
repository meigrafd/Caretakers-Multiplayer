-- Machines on the boat and in the world (not the player's own fabricator).
--
-- Whoever starts a job runs it (the one who handles owns, arkiv.md pattern 4):
-- the machine in their game hands out the result, the other games mirror the
-- job for the look and empty their output just before its DropItem (a
-- pre-hook) and in the tick. The owner's output reaches the others as a drop
-- (drops.lua sends drops next to a machine it runs whatever the distance).
-- A machine nobody has used yet belongs to the host.
--
-- Fabricators: whoever queues pays for it in their own game; the queue is
-- mirrored to the others (fabq), whose games take the materials at queue time,
-- so the mirror puts back exactly what was taken (and lends what was missing
-- for the queue to be accepted). Cancelling is mirrored the same way (fabx).
--
-- Recyclers: one game works, the game of the zone the recycler stands in
-- (the host's, unless a guest is far away in a zone of its own). The other
-- copies are held with the game's own gate: CanStartRecycling asks that the
-- recycler does not carry the actor tag "Recycling" (read in the game's
-- program, BP_Module_MasterRecycler, 2026-12-18), so a held copy carries it
-- and neither eats its intake nor hands anything out. What a player puts in
-- at the screen (the VoyageBaseInventory) is a container like any crate and
-- shared by boxes.lua, so every game shows the same fill and the working
-- game eats it for all. Before, each copy kept its own input and the player
-- standing next to a working copy took the job over: two players at one
-- recycler, each with input of their own, took it from each other every half
-- second, each emptying the other's output (report 20261218-211521; one saw
-- it full, the other empty). Earlier still both games sent the whole input
-- on every start and added what came, so it doubled each round (2026-11-16).
-- What is thrown in (the hidden intake) counts in the working game only; a
-- held copy's is emptied.
--
-- Up to eight players: the owner of a machine is a slot. Two players taking
-- the same machine within the network delay each saw the other's claim last
-- and both gave it up, so nothing came out anywhere. The host settles it: for
-- every claim it handles, its own included, it says who has the machine now
-- (mown), in the order the claims reached it, and that is what counts. It
-- settles each claim as it arrives, by the wire id in the message, also for
-- a machine it has not loaded (far away): settling only once the claim was
-- applied to its own copy left two guests far from the host each giving the
-- machine to the other. When a player leaves, its machines go back to the
-- host in every game.
local M = {}
-- At most one heavy scan per tick (slots.lua): the fabricator walk is one.
local slots = require("slots")
local native = require("native")
local log = require("log")
local recrun = require("recrun")

local FAB_CLASS = "/Script/Voyage.VoyageFabricatorComponent"
local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"
local PAWN_CLASS = "/Script/Engine.Pawn"
local SCAN_EVERY = 3
local RECYCLER = "/Game/Blueprints/Modules/Utility/BP_Module_MasterRecycler.BP_Module_MasterRecycler_C"
local OUTPUT = "/Game/Blueprints/Fabrication/BP_Physical_Inventory_Output.BP_Physical_Inventory_Output_C"
local NEAR_RECYCLER = 800
-- The queue watch (watchQueues): fabricators this near are read once a second.
local QUEUE_NEAR, QUEUE_EVERY = 3000, 1

local net, localPC, now, props, boxes, isHost
local applying = false
local hooked = false
local machinePaths, lastScan = {}, -100
local jobOwner = {}         -- machine actor path -> slot of the player whose game runs it
-- For drift.lua, per path as jobOwner: the machine's wire id (a machine built
-- this session has a path of its own in each game, its wire id is the same
-- everywhere) and when its owner was last set here (os.clock).
local jobKey, jobAt = {}, {}
-- Host: wire id -> the slot it last said has the machine (mown). A claim
-- parked until the machine is indexed sets the owner when it is replayed,
-- to this, so a later claim settled meanwhile is not undone.
local said = {}
-- slot -> how often it has left: a parked line is stamped with these when it
-- first comes, and replayed after a player it names has left it is dropped
-- (the leave already gave that player's machines back to the host).
M.left = {}

-- The own slot. Before it is known (never in a running session) a mark of
-- its own, so an own claim still counts as mine.
local function mine()
    return net.me or (isHost and net.HOST) or "me"
end

local function who(slot)
    if slot == mine() then return "me" end
    return "player " .. tostring(slot)
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- wireId: the machine's id as it goes on the wire (props.wire), when known.
local function setOwner(actor, slot, wireId)
    if not (actor and actor:IsValid()) then return end
    local p = pathOf(actor)
    if jobOwner[p] ~= slot then
        log.debug("machines: %s now runs on %s", actor:GetFName():ToString(), who(slot))
    end
    -- Stamped on every claim, also one by the same owner: each call stands for
    -- a line every game gets (fabq, recin, mown), so a guest that joined since
    -- the last change now has this entry too, and the host's per-guest cutoff
    -- (drift.lua) must count it. Stamped only on a new owner, a re-claim after
    -- a guest joined stayed out of the host's digest for that guest for ever.
    jobAt[p] = os.clock()
    jobOwner[p] = slot
    if wireId then jobKey[p] = tostring(wireId) end
    if M.holdRecycler then M.holdRecycler(actor) end
end

-- A machine nobody has claimed runs in the game of this game's zone leader
-- (zone.lua): the host's, unless this player is far from the host. Always the
-- host's, a fabricator on a guest's boat far away that made the parts for its
-- blueprints by itself (no QueueItem, no claim) had its output thrown away
-- there, waiting for the host's game, which had not even loaded the boat
-- (report 20261208-193925: 33 parts gone).
-- Nobody has claimed it: the game of the zone the machine stands in
-- (zone.authorityAt), so the host's game, which also loads a far zone's
-- world, does not run the jobs of a far guest's machines.
local function runsJobAt(actorPath)
    local o = jobOwner[actorPath]
    if o then return o == mine() end
    local z = package.loaded.zone
    if z and z.authorityAt then
        local ok, slot = pcall(function()
            local a = StaticFindObject(actorPath)
            if not (a and a:IsValid()) then return nil end
            return z.authorityAt(a:K2_GetActorLocation())
        end)
        if ok and slot then return slot == mine() end
    end
    return ((z and z.leader and z.leader()) or net.HOST) == mine()
end

-- Recyclers: see the top. Holding is writing the tag; done when the list of
-- machines is made (every SCAN_EVERY), when boxes.lua first sees a
-- recycler's input, and in the recycler's own work call should a copy still
-- start. Only a difference is written.
local HOLD = { TAG = "Recycling", held = 0, freed = 0 }
M.HOLD = HOLD
local function isRecycler(actor)
    return actor:GetClass():GetFName():ToString():find("Module_Recycler", 1, true) ~= nil
end
local function holdRecycler(actor)
    if not (actor and actor:IsValid() and isRecycler(actor)) then return end
    local want = not runsJobAt(pathOf(actor))
    local names, has = {}, false
    actor.Tags:ForEach(function(_, v)
        local name = v:get():ToString()
        if name == HOLD.TAG then has = true else names[#names + 1] = name end
    end)
    if want then
        local hidden = actor.HiddenPhysicalRecycleInventory
        if hidden and hidden:IsValid() and hidden:GetTotalNumItems() > 0 then hidden:ClearItems(true) end
    end
    if has == want then return end
    if want then
        actor.Tags[#names + 1] = FName(HOLD.TAG)
        HOLD.held = HOLD.held + 1
    else
        actor.Tags:Empty()
        for i, name in ipairs(names) do actor.Tags[i] = FName(name) end
        HOLD.freed = HOLD.freed + 1
    end
    log.debug("machines: recycler %s %s", actor:GetFName():ToString(),
        want and "works in another game, held here (the game's own gate)" or "works here now, no longer held")
end
function M.holdRecycler(actor)
    local ok, err = pcall(holdRecycler, actor)
    if not ok then log.error("machines: holding a recycler: %s", tostring(err)) end
end

-- Host: tells every guest who has the machine now (see the top). id: the
-- machine's wire id.
local function confirm(id, slot)
    if not isHost or type(slot) ~= "number" or not id then return end
    said[tostring(id)] = slot
    net.send("mown", id, slot)
end

-- Who has the machine after a claim by `from`: on the host the last word it
-- said, a guest takes the claim until the host's word comes.
local function claimed(id, from)
    if isHost then return said[tostring(id)] or from end
    return from
end

-- Blueprints are build.lua's: as machines the copy's queue was sent back and
-- the placer's queue went 1 -> 2 (petrol generator, 2026-11-20).
local function isMachine(owner)
    return owner and owner:IsValid() and not owner:IsA(StaticFindObject(PAWN_CLASS))
        and not owner:GetClass():GetFName():ToString():find("Location_Fabricator", 1, true)
end

local function fabOf(id)
    local pc = props.findById(id)
    if not (pc and pc:IsValid()) then return nil end
    local owner = pc:GetOwner()
    local fab = owner and owner:IsValid() and owner:GetComponentByClass(StaticFindObject(FAB_CLASS))
    if fab and fab:IsValid() then return fab, owner end
end

-- Every inventory the fabricator may take from or refund to: the player's own
-- and the ones it sees nearby (boxes, vaults).
local function inventoriesFor(fab)
    local list, seen = {}, {}
    local function add(inv)
        if not (inv and inv:IsValid()) then return end
        local a = inv:GetAddress()
        if seen[a] then return end
        seen[a] = true
        list[#list + 1] = inv
    end
    local pawn = localPC().Pawn
    for _, c in ipairs(pawn:K2_GetComponentsByClass(StaticFindObject(INV_CLASS)) or {}) do
        local okG, inv = pcall(function() return c:get() end)
        add((okG and inv) or c)
    end
    -- Both are arrays of weak pointers (TArray<TWeakObjectPtr<...>>), read
    -- element by element: an element is the weak pointer, its Get the
    -- inventory, a null one when that is gone (add() leaves it out).
    -- Never with ForEach: UE4SS hands ForEach's element out as a parameter,
    -- and does not do that for a weak pointer ("[push_weakobjectproperty]
    -- Error: Operation::GetParam is not supported", LuaTArray.cpp and
    -- LuaUObject.cpp of UE4SS 4), so it failed at the first element of such an
    -- array, every time. On 2026-12-06 that was taken for one stale entry:
    -- every inventory was missing from the snapshot below, so what a mirrored
    -- queue took out of them was never put back, and materials vanished in the
    -- game that only mirrored the job. The element-wise read mended it, but
    -- ForEach stayed and still failed, so every mirrored job wrote "an entry
    -- could not be read" although all had been read (host's log 2026-12-20,
    -- 01:11:16, 31 found); and each element was asked Get a second time as an
    -- object, a failed call apiece.
    local unread = {}
    for _, field in ipairs({ "CurrentInventories", "CurrentVaults" }) do
        local n = 0
        pcall(function() n = fab[field]:GetArrayNum() end)
        for i = 1, n do
            local okE, inv = pcall(function() return fab[field][i]:Get() end)
            if okE then
                add(inv)
            else
                unread[#unread + 1] = string.format("%s[%d]: %s", field, i, log.errorLine(inv))
            end
        end
    end
    if #unread > 0 then
        log.error("machines: %d of the fabricator's inventories could not be read, %d found (%s)", #unread, #list,
            table.concat(unread, "; ", 1, math.min(#unread, 3)))
    end
    return list
end

local function snapshot(list)
    local s = {}
    for i, inv in ipairs(list) do s[i] = boxes.counts(inv) end
    return s
end

local function restore(list, before)
    local moved = 0
    for i, inv in ipairs(list) do
        if inv:IsValid() then
            local d, any = boxes.diff(boxes.counts(inv), before[i])
            if any then
                boxes.apply(inv, d)
                for _, n in pairs(d) do moved = moved + math.abs(n) end
            end
        end
    end
    return moved
end

local function entries(m)
    local list = {}
    local function add(k, v)
        local okK, key = pcall(function() return k:get() end)
        key = (okK and key) or k
        local okV, val = pcall(function() return v:get() end)
        val = (okV and val) or v
        if key and tonumber(val) then list[#list + 1] = { item = key, n = tonumber(val) } end
    end
    if type(m) == "table" then
        for k, v in pairs(m) do add(k, v) end
    else
        pcall(function() m:ForEach(add) end)
    end
    return list
end

-- What the queue needs, lent to the player's inventory so the game accepts it.
local function lend(fab, item, count)
    local inv = localPC():GetInventoryComponent(1)
    if not (inv and inv:IsValid()) then return end
    local r = {}
    fab:CalculateFabricationRequirements(item, r, count)
    local res = r.Result or r
    for _, field in ipairs({ "ItemsRequired", "MaterialsRequired" }) do
        for _, e in ipairs(entries(res[field])) do
            if e.n > 0 then inv:AddItems({ [e.item] = e.n }, true, false, 0) end
        end
    end
end

local function mirrorQueue(id, path, count, from)
    local fab, owner = fabOf(id)
    if not fab then log.warn("machines: producer %s does not exist here", tostring(id)) return end
    setOwner(owner, claimed(id, from), id)
    local item = boxes.loadItem(path)
    if not item then log.warn("machines: cannot find %s", path) return end
    local list = inventoriesFor(fab)
    local before = snapshot(list)
    local q0 = fab:GetQueueLength()
    applying = true
    local ok, err = pcall(function()
        fab:QueueItem(item, count)
        if fab:GetQueueLength() <= q0 then
            lend(fab, item, count)
            fab:QueueItem(item, count)
        end
    end)
    applying = false
    M.rebase(fab)
    local moved = restore(list, before)
    -- A failed mirror is an error; a working one only debug detail.
    local report = ok and log.debug or log.error
    report("machines: queued %s x%d in %s as player %s: %s, queue %d -> %d, %d items back", path:match("[^%.]+$") or path,
        count, id, tostring(from), ok and "ok" or tostring(err), q0, fab:GetQueueLength(), moved)
end

local function mirrorCancel(id, what, index, from)
    local fab = fabOf(id)
    if not fab then return end
    local list = inventoriesFor(fab)
    local before = snapshot(list)
    applying = true
    local ok, err = pcall(function()
        if what == "current" then fab:CancelCurrentItem()
        elseif what == "all" then fab:RemoveAllFromQueue()
        elseif what == "index" then fab:RemoveFromQueue(index) end
    end)
    applying = false
    M.rebase(fab)
    restore(list, before)
    local report = ok and log.debug or log.error
    report("machines: canceled %s %s in %s as player %s: %s, queue %d", what, tostring(index or ""), id, tostring(from),
        ok and "ok" or tostring(err), fab:GetQueueLength())
end

local function sendFor(ctx, kind, ...)
    if applying then return end
    local fab = ctx:get()
    local owner = fab:GetOwner()
    if not isMachine(owner) then return end
    local id = boxes.idOfActor(owner)
    if not id then return end
    if kind == "fabq" then setOwner(owner, mine(), props.wire(id)) end
    net.send(kind, props.wire(id), ...)
    if kind == "fabq" then confirm(props.wire(id), mine()) end
end

local hookedNames, lastArm = {}, -100

local function arm()
    if hooked or now() - lastArm < 10 then return end
    lastArm = now()
    local hooks = {
        { "QueueItem", function(ctx, item, count)
            local it = item:get()
            if not applying then M.expect(ctx:get(), pathOf(it), count:get()) end
            sendFor(ctx, "fabq", pathOf(it), count:get())
            log.debug("machines: queued %s x%d", it:GetFName():ToString(), count:get())
        end },
        { "CancelCurrentItem", function(ctx) sendFor(ctx, "fabx", "current", 0) end },
        { "RemoveAllFromQueue", function(ctx) sendFor(ctx, "fabx", "all", 0) end },
        { "RemoveFromQueue", function(ctx, index) sendFor(ctx, "fabx", "index", index:get()) end },
    }
    hooks[#hooks + 1] = { RECYCLER .. ":RecycleFromInventory", function(ctx, inventory)
        local inv = inventory:get()
        local owner = ctx:get()
        local id = boxes.idOfActor(owner)
        if not (id and inv and inv:IsValid()) then return end
        if runsJobAt(pathOf(owner)) then return end
        -- A copy that works in another game started all the same (not held
        -- yet): held from now on, and what was thrown in here is emptied.
        -- The screen's input is not touched: it is the shared one.
        M.holdRecycler(owner)
        local hidden = owner.HiddenPhysicalRecycleInventory
        if hidden and hidden:IsValid() and hidden:GetAddress() == inv:GetAddress() then inv:ClearItems(true) end
    end }
    -- The backpack puts out by such an outlet as well; its speed on a boat (drops.lua).
    hooks[#hooks + 1] = { OUTPUT .. ":UpdateOutputVelocity", function(ctx)
        local d = package.loaded.drops
        if d and d.TOSS then d.TOSS.steady(ctx:get()) end
    end }
    hooks[#hooks + 1] = { OUTPUT .. ":DropItem", function(ctx)
        local owner = ctx:get():GetOwner()
        if not isMachine(owner) or runsJobAt(pathOf(owner)) then return end
        local out = owner.OutputInventoryNew
        if out and out:IsValid() and out:GetTotalNumItems() > 0 then
            -- Read before the clear, and only for the debug line.
            local what = log.debugOn and boxes.encode(boxes.counts(out))
            out:ClearItems(true)
            if log.debugOn then log.debug("machines: my copy of %s does not drop %s (owner's will come)", owner:GetFName():ToString(), what) end
        end
    end }
    local left = 0
    for _, h in ipairs(hooks) do
        local fn = h[2]
        local target = h[1]:find(":", 1, true) and h[1] or (FAB_CLASS .. ":" .. h[1])
        if not hookedNames[target] then
            -- A blueprint function can only be hooked once its class is loaded.
            local ok, err = pcall(RegisterHook, target, function(...)
                local okH, errH = pcall(fn, ...)
                if not okH then log.error("machines: hook %s: %s", target:match("[^:]+$"), tostring(errH)) end
            end)
            if ok then hookedNames[target] = true else left = left + 1 end
            if ok then log.debug("machines: hook %s ok", target:match("[^%.]+$"))
            else log("machines: hook %s %s", target:match("[^%.]+$"), tostring(err)) end
        end
    end
    hooked = left == 0
end

-- Machines that hand out items: fabricators (not the player's) and recyclers.
local machines = {}         -- { actor = path, out = output inventory path, fab = fabricator path }

local function scan()
    lastScan = now()
    machines, machinePaths = {}, {}
    local ok, comps = pcall(native.all, "VoyageFabricatorComponent", 0x10)
    for _, c in ipairs((ok and comps) or {}) do
        pcall(function()
            local owner = c:GetOwner()
            if isMachine(owner) then
                local out = owner.OutputInventoryNew
                local m = { actor = pathOf(owner), fab = pathOf(c) }
                if out and out:IsValid() then m.out = pathOf(out) machinePaths[#machinePaths + 1] = m.out end
                machines[#machines + 1] = m
            end
        end)
    end
    for _, a in ipairs(boxes.modulesNamed("Recycler")) do
        M.holdRecycler(a)
        pcall(function()
            local out = a.OutputInventoryNew
            local m = { actor = pathOf(a), recycler = true }
            if out and out:IsValid() then m.out = pathOf(out) machinePaths[#machinePaths + 1] = m.out end
            machines[#machines + 1] = m
        end)
    end
end

-- The scan when it is due and this tick's heavy-scan slot is free (slots.lua);
-- refused, the callers use the last list for a tick or two. The first one in
-- a world runs anyway: with no list at all a drop next to a machine would be
-- taken for a loose one.
local function refresh()
    if now() - lastScan < SCAN_EVERY then return end
    if slots.take("machines", lastScan <= -100) then scan() end
end

function M.runsJob(m) return runsJobAt(m.actor) end

-- The machine within radius of a location.
-- Where the machines stand, for a quick distance check of many items at once.
function M.positions()
    refresh()
    local out = {}
    for _, m in ipairs(machines) do
        local a = StaticFindObject(m.actor)
        if a and a:IsValid() then out[#out + 1] = a:K2_GetActorLocation() end
    end
    return out
end

function M.nearMachine(loc, radius)
    refresh()
    for _, m in ipairs(machines) do
        local a = StaticFindObject(m.actor)
        if a and a:IsValid() then
            local l = a:K2_GetActorLocation()
            local dx, dy, dz = l.X - loc.X, l.Y - loc.Y, l.Z - loc.Z
            if dx * dx + dy * dy + dz * dz < radius * radius then
                return m
            end
        end
    end
end

-- Where a machine that runs here has something to hand out (props.lua, solidTick).
function M.outlets()
    local at = {}
    for _, m in ipairs(machines) do
        if m.out and runsJobAt(m.actor) then
            local out = StaticFindObject(m.out)
            if out and out:IsValid() and out:GetTotalNumItems() > 0 then
                local c = StaticFindObject(m.actor).BP_Physical_Inventory_Output
                if c and c:IsValid() then at[#at + 1] = c:K2_GetComponentLocation() end
            end
        end
    end
    return at
end

-- A machine whose job runs in another game never hands anything out here.
local function emptyOutputs()
    refresh()
    for _, m in ipairs(machines) do
        if m.out and not runsJobAt(m.actor) then
            local out = StaticFindObject(m.out)
            if out and out:IsValid() and out:GetTotalNumItems() > 0 then
                local what = log.debugOn and boxes.encode(boxes.counts(out))
                out:ClearItems(true)
                if log.debugOn then log.debug("machines: emptied my copy's output (%s), owner's comes as drop", what) end
            end
        end
    end
end

-- The queue watch. A guest's QueueItem at a fabricator went unseen by the
-- hook (report 20261211-225431: a guest queued ammo at the screen, the copper
-- left his crate, no hook call, no fabq): the host's copy stayed empty and
-- his game, not the owner, threw the ammo away. So the queues of fabricators
-- near this player are read once a second, the items not counting the
-- dependencies (the same item queued again adds to its entry, 2026-12-11
-- live). What grew without a hook call here is sent as this player's queue,
-- as the hook does. The queue a fabricator has when first seen (a save's) is
-- only the baseline; mirrored jobs are taken in as they are applied.
local Q = { seen = {}, expected = {}, at = -100 }

local function queuedItems(fab)
    local t = {}
    local q = fab.ItemQueue
    for i = 1, q:GetArrayNum() do
        local e = q[i]
        if not e.bIsDependency then
            local p = pathOf(e.Item)
            if p then t[p] = (t[p] or 0) + e.Count end
        end
    end
    return t
end

-- The hook's own queue: the watch does not send it again.
function M.expect(fab, itemPath, count)
    local k = pathOf(fab)
    if not (k and itemPath) then return end
    local e = Q.expected[k] or {}
    Q.expected[k] = e
    e[itemPath] = (e[itemPath] or 0) + (tonumber(count) or 0)
end

-- After a mirrored job or cancel: the queue as it is now is the baseline.
function M.rebase(fab)
    pcall(function()
        local k = pathOf(fab)
        Q.seen[k], Q.expected[k] = queuedItems(fab), nil
    end)
end

local function watchQueue(m, fab, owner)
    local k = m.fab
    local now_ = queuedItems(fab)
    local before, exp = Q.seen[k], Q.expected[k] or {}
    Q.seen[k], Q.expected[k] = now_, nil
    if not before then return end
    for item, n in pairs(now_) do
        local grew = n - (before[item] or 0) - (exp[item] or 0)
        if grew > 0 then
            local id = boxes.idOfActor(owner)
            if id then
                local wire = props.wire(id)
                setOwner(owner, mine(), wire)
                net.send("fabq", wire, item, grew)
                confirm(wire, mine())
                log("machines: queue in %s grew without the hook: %s x%d sent", owner:GetFName():ToString(),
                    item:match("[^%.]+$") or item, grew)
            end
        end
    end
end

local function watchQueues()
    if now() - Q.at < QUEUE_EVERY then return end
    Q.at = now()
    local me
    pcall(function() me = localPC().Pawn:K2_GetActorLocation() end)
    if not me then return end
    for _, m in ipairs(machines) do
        if m.fab and not m.recycler then
            local ok, err = pcall(function()
                local owner = StaticFindObject(m.actor)
                local fab = StaticFindObject(m.fab)
                if not (owner and owner:IsValid() and fab and fab:IsValid()) then return end
                local l = owner:K2_GetActorLocation()
                if (me.X - l.X) ^ 2 + (me.Y - l.Y) ^ 2 + (me.Z - l.Z) ^ 2 >= QUEUE_NEAR ^ 2 then
                    -- Out of reach: a fresh baseline when it comes near again.
                    Q.seen[m.fab], Q.expected[m.fab] = nil, nil
                    return
                end
                watchQueue(m, fab, owner)
            end)
            if not ok then log.debug("machines: queue watch %s: %s", tostring(m.fab), tostring(err)) end
        end
    end
end

-- Another player started this recycler: its output comes from their game.
local function recyclerTaken(id, from)
    local pc = props.findById(id)
    local owner = pc and pc:IsValid() and pc:GetOwner()
    if not (owner and owner:IsValid()) then log.warn("machines: mill %s does not exist here", tostring(id)) return end
    setOwner(owner, claimed(id, from), id)
end

-- Guest: the host's word on who has a machine. It comes after the claims it
-- settles, so it replaces what this game assumed from them.
local function ownerSaid(id, slot)
    local pc = props.findById(id)
    local owner = pc and pc:IsValid() and pc:GetOwner()
    if not (owner and owner:IsValid()) or not slot then return end
    setOwner(owner, slot, id)
end

-- A player has left: what it ran is the host's again, in every game alike
-- (no message needed), or the others would empty their output for ever.
local listening = false
local function listen()
    if listening or not M.peers then return end
    listening = true
    M.peers.onLeave(function(slot)
        M.left[slot] = (M.left[slot] or 0) + 1
        for path, owner in pairs(jobOwner) do
            if owner == slot then
                jobOwner[path], jobKey[path], jobAt[path] = nil, nil, nil
                log.debug("machines: %s back on host, player %d has left", path:match("[^%.]+$") or path, slot)
            end
        end
        for id, owner in pairs(said) do
            if owner == slot then said[id] = nil end
        end
    end)
end

function M.init(netModule, logFn, localPCFn, nowFn, propsModule, boxesModule, host)
    net, log, localPC, now, props, boxes, isHost = netModule, log.of(logFn), localPCFn, nowFn, propsModule, boxesModule, host
    recrun.init(netModule, nowFn, propsModule, boxesModule and boxesModule.idOfActor)
    if boxesModule then boxesModule.onRecycler = M.holdRecycler end
end

function M.reset()
    machinePaths, machines, lastScan, jobOwner, jobKey, jobAt, said = {}, {}, -100, {}, {}, {}, {}
    Q.seen, Q.expected, Q.at = {}, {}, -100
    if HOLD.held + HOLD.freed > 0 then log("machines: recyclers held %d times and freed %d times in this world", HOLD.held, HOLD.freed) end
    HOLD.held, HOLD.freed = 0, 0
    recrun.reset()
end

-- For drift.lua: who runs which machine, by path, with each one's wire id and
-- when its owner was last set. Read only.
function M.ledger() return jobOwner, jobKey, jobAt end

-- drift.lua's repair. take: the host's word on who runs the machine (its
-- wire id), as its mown line. extra: an owner only this game knows. That is
-- a claim of this game's own that never reached the host (fabq, recin), and
-- it came with a job: given up here, the job's output would be thrown away
-- in this game and made in none; said again as fabq it would be queued
-- twice. So the claim alone is said again, "mclaim|<wire id>": the host
-- takes it when nobody has the machine there and tells everyone (mown), or
-- answers with the owner it has. An entry without a wire id cannot be named
-- to the host and is left.
M.heal = {
    take = function(id, slot)
        local n = tonumber(slot)
        if not n then error("no slot") end
        local pc = props.findById(id)
        local owner = pc and pc:IsValid() and pc:GetOwner()
        if not (owner and owner:IsValid()) then error("the machine is not here") end
        setOwner(owner, n, id)
    end,
    extra = function(id)
        for path in pairs(jobOwner) do
            if jobKey[path] == id then
                net.sendHost("mclaim", id)
                return
            end
        end
        error("claimed here only and without an id (" .. tostring(id) .. "), left as it is")
    end,
}

-- How many sounds a recycler plays: the boat's recycler was louder for a
-- guest while it worked, not for the host (user 2026-12-14), and nothing in
-- the logs said why. Logged when the count changes; two recyclers at most,
-- every 2 s, a component list each: well under a millisecond.
-- A fabricator's working sound was not heard by the host playing alone (user
-- 2026-12-15), and again on 2026-12-20: only the first job after switching
-- it on had sound, minutes later it was back by itself. The line written
-- then said "plays true" for both of its sounds while nothing was heard, so
-- playing is not what tells. Read live (2026-12-20): AudioEjector is the
-- module's own sound, on which the game sets ModuleState, PowerState and
-- WorkIntensity and which it stops 8 s after a shutdown; AudioEmitter only
-- gets the blueprint's triggers. Both play MTS_Sys_Fabricator. Logged is
-- everything that steers that sound, when any of it changes: the blueprint's
-- IsPrinting, the job and the pause, the module's state and workload, and for
-- each sound its play state and the parameters the game has set on it. The
-- next time the sound is missing the line of that moment says which of them
-- is not what it is while the sound is there. Read only for
-- BP_Module_Fabricator_C, whose header declares the fields.
local voices = { at = -100, last = {} }
local VOICE = {
    PLAY = { [0] = "playing", "stopped", "paused", "fading in", "fading out" },     -- EAudioComponentPlayState
    STATE = { [0] = "off", "standby", "on" },                                       -- EVoyageModuleState
    PARAM = { [1] = "BoolParam", [2] = "IntParam", [3] = "FloatParam" },            -- EAudioParameterType
}
local function voiceOf(c)
    if not (c and c:IsValid()) then return "none" end
    local s = { VOICE.PLAY[tonumber(c:GetPlayState())] or "?" }
    local list = c.InstanceParameters
    for i = 1, #list do
        local p = list[i]
        local field = VOICE.PARAM[tonumber(p.ParamType)]
        if field then
            local v = p[field]
            s[#s + 1] = p.ParamName:ToString() .. "=" .. (type(v) == "number" and string.format("%.2g", v) or tostring(v))
        end
    end
    return table.concat(s, " ")
end
local function fabricatorVoice(m, a)
    if a:GetClass():GetFName():ToString() ~= "BP_Module_Fabricator_C" then return end
    local fab = StaticFindObject(m.fab)
    if not (fab and fab:IsValid()) then return end
    local mc = a.ModuleComponent
    local module = "-"
    if mc and mc:IsValid() then
        module = string.format("%s wanted %s power %s workload %.2f", VOICE.STATE[tonumber(mc.ModuleState)] or "?",
            VOICE.STATE[tonumber(mc.DesiredModuleState)] or "?", tostring(mc.bHasPower), mc.WorkloadVisualization)
    end
    local emitter, ejector = voiceOf(a.AudioEmitter), voiceOf(a.AudioEjector)
    local text = table.concat({ tostring(a.IsPrinting), tostring(fab.bPaused), module, emitter, ejector }, "|")
    if voices.last[m.actor] == text then return end
    local first = voices.last[m.actor] == nil
    voices.last[m.actor] = text
    if first and a.IsPrinting ~= true then return end       -- an idle one at the first look says nothing
    local far = -1
    pcall(function()
        local p, l = localPC().Pawn:K2_GetActorLocation(), a:K2_GetActorLocation()
        far = math.sqrt((p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2) / 100
    end)
    log.debug("machines: fabricator %s printing %s (job %d, paused %s, module %s, emitter %s, ejector %s, %.0f m from me, runs here: %s)",
        m.actor:match("[^.]+$") or m.actor, tostring(a.IsPrinting), fab.CurrentFabricationId, tostring(fab.bPaused),
        module, emitter, ejector, far, tostring(runsJobAt(m.actor)))
end
local function watchVoices()
    if not log.debugOn or now() - voices.at < 2 then return end
    voices.at = now()
    local cls = StaticFindObject("/Script/Engine.AudioComponent")
    if not (cls and cls:IsValid()) then return end
    for _, m in ipairs(machines) do
        if m.fab then
            local ok, err = pcall(function()
                local a = StaticFindObject(m.actor)
                if a and a:IsValid() then fabricatorVoice(m, a) end
            end)
            -- Once: a read that fails does so every 2 s.
            if not ok and not voices.failed then
                voices.failed = true
                log.error("machines: a fabricator's sound could not be read: %s", log.errorLine(err))
            end
        end
        if m.recycler then
            pcall(function()
                local a = StaticFindObject(m.actor)
                if not (a and a:IsValid()) then return end
                local playing, names = 0, {}
                for _, e in ipairs(a:K2_GetComponentsByClass(cls) or {}) do
                    local c = e.get and e:get() or e
                    if c:IsValid() and c:IsPlaying() then
                        playing = playing + 1
                        local snd = c.Sound
                        names[#names + 1] = (snd and snd:IsValid()) and snd:GetFName():ToString() or c:GetFName():ToString()
                    end
                end
                local text = playing .. ":" .. table.concat(names, ",")
                if voices.last[m.actor] ~= text then
                    voices.last[m.actor] = text
                    log.debug("machines: recycler %s plays %d sound(s): %s (runs here: %s)",
                        m.actor:match("[^.]+$") or m.actor, playing, table.concat(names, ", "), tostring(runsJobAt(m.actor)))
                end
            end)
        end
    end
end

function M.tick()
    listen()
    arm()
    emptyOutputs()
    watchQueues()
    watchVoices()
    recrun.tick(machines, runsJobAt)
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "recrun" then
        if msg.from and msg.from ~= mine() then recrun.handle(msg, runsJobAt) end
        return true
    end
    if kind ~= "recin" and kind ~= "fabq" and kind ~= "fabx" and kind ~= "mown" and kind ~= "mclaim" then return false end
    -- A claim or a job always has a sender, and never this game: applied to
    -- its own machine it would give the machine away and queue the job twice.
    if not msg.from or msg.from == mine() then return true end
    local stamp = (M.left[msg.from] or 0) .. "/" .. (kind == "mown" and (M.left[tonumber(msg[4])] or 0) or "")
    if msg.leftStamp == nil then
        msg.leftStamp = stamp
    elseif msg.leftStamp ~= stamp then
        log.debug("machines: %s for %s dropped, the player has left", kind, tostring(msg[3]))
        return true
    end
    -- A claim said again by a guest's repair (M.heal): only the host answers.
    if kind == "mclaim" then
        if not isHost then return true end
        local id = msg[3]
        local has = id and said[tostring(id)]
        if has and has ~= msg.from then
            -- Somebody else's by the host's word: that word once more, to the asker.
            net.sendTo(msg.from, "mown", id, has)
            return true
        end
        if id then
            log("machines: %s claims %s again (its claim had not come here)", who(msg.from), tostring(id))
            confirm(id, msg.from)
            local pc = props.findById(id)
            local owner = pc and pc:IsValid() and pc:GetOwner()
            if owner and owner:IsValid() then setOwner(owner, msg.from, id) end
        end
        return true
    end
    -- Host: a claim is settled as it arrives, once (settled: a parked claim
    -- replayed later sends no second, late mown), and the owner set now when
    -- the machine is here.
    if isHost and (kind == "fabq" or kind == "recin") and not msg.settled then
        msg.settled = true
        confirm(msg[3], msg.from)
        local pc = props.findById(msg[3])
        local owner = pc and pc:IsValid() and pc:GetOwner()
        if owner and owner:IsValid() then setOwner(owner, msg.from, msg[3]) end
    end
    -- The machine here but not indexed yet (P18): handled once props' next
    -- index pass is done. Every job is kept (fabq/fabx in order), the newest
    -- owner word only.
    if not props.findById(msg[3]) and props.parkIfUnsure((kind == "mown" or kind == "recin") and kind or nil, msg[3],
        function() M.handle(msg) end) then
        return true
    end
    if kind == "mown" then
        if not isHost and msg.from == net.HOST then ownerSaid(msg[3], tonumber(msg[4])) end
    elseif kind == "recin" then
        recyclerTaken(msg[3], msg.from)
    elseif kind == "fabq" then
        mirrorQueue(msg[3], msg[4], tonumber(msg[5]) or 1, msg.from)
    elseif kind == "fabx" then
        mirrorCancel(msg[3], msg[4], tonumber(msg[5]), msg.from)
    end
    return true
end

return M
