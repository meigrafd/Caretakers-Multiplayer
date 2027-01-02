-- The game side of the test rig (bench/rig.py). Not part of the mod: rig.py puts this file
-- in front of every command and drops both as io/<name>/cmd.lua into a running game
-- (main.lua's test engine). It runs on the game thread and answers with one line of JSON.
-- The commands are described in bench/README.md; rig.py's COMMANDS lists what each one takes.
local native, power, json, persist = require("native"), require("power"), require("json"), require("persist")
local NP = power.NP
local BANNED = native.LIVE_BANNED
local PERSIST = "VoyagePersistentActorComponent"
local FACTORY = "/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory"
local PLAYER_INVENTORY = 1      -- EVoyageInventoryType::PlayerInventory
local WALK_NEAR = 60            -- cm
local WALK_STUCK = 3            -- s without getting nearer
-- The mod writes what its pcall catches into the log as an error; a refusal here is none.
local function pcall(fn, ...) return xpcall(fn, function(e) return e end, ...) end
local RIG, C = {}, {}
local id, over

-- Answers ------------------------------------------------------------------------

local function finish(ok, value)
    if over then return end
    -- json.lua writes a line a value; line breaks inside a text are escaped.
    local line = json.encode({ id = id, ok = ok, value = value }):gsub("\n%s*", "")
    over = true
    Coop.say("%s", "RIG " .. line)
    Coop.done()
end
local function fail(fmt, ...) error(string.format(fmt, ...), 0) end
local function guard(fn)
    local ok, err = pcall(fn)
    if not ok then finish(false, (tostring(err):gsub("\nstack traceback:.*", ""))) end
end
-- UE4SS takes whole milliseconds only.
local function later(ms, fn) Coop.after(math.floor(ms), function() guard(fn) end) end

-- Helpers ------------------------------------------------------------------------

local function alive(o) return o ~= nil and o:IsValid() end
local function class(path) return StaticFindObject(path) end
local function className(o) return o:GetClass():GetFName():ToString() end
local function name(o) return o:GetFName():ToString() end
local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end
local function round(n) return math.floor(n * 10 + 0.5) / 10 end
-- -180 to 180; the game counts a view down from 360.
local function angle(a) return round((a + 180) % 360 - 180) end
local function xyz(v) return { x = round(v.X), y = round(v.Y), z = round(v.Z) } end
local function away(a, b) return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) end

-- The player here: the body or the vehicle it drives, and its controller.
local function me()
    local pc = Coop.localPC()
    local pawn = alive(pc) and pc.Pawn
    if not (pawn and alive(pawn)) then fail("no player in a world") end
    return pawn, pc
end

-- At the wheel the pawn is the boat: a teleport moved the whole boat, and the cables on
-- it flew about in every game (2027-01-02).
local function onFoot()
    local pawn, pc = me()
    if not pawn:IsA(class("/Script/Engine.Character")) then fail("in a vehicle; get out first, or the vehicle is moved") end
    return pawn, pc
end

local function find(key)
    local slot = key:match("^player(%d+)$")
    local a
    if slot then a = Coop.peers.puppet(tonumber(slot)) else a = power.resolveKey(key) end
    if not (a and alive(a)) then fail("not here: %s", key) end
    return a
end

-- "x,y,z", a key, or "playerN" -> a place, and the object it is the place of.
local function spot(at)
    local x, y, z = tostring(at or ""):match("^%s*(%-?[%d%.]+)%s*,%s*(%-?[%d%.]+)%s*,%s*(%-?[%d%.]+)%s*$")
    if x then return { X = tonumber(x), Y = tonumber(y), Z = tonumber(z) } end
    if not at then fail("at is missing") end
    local a = find(tostring(at))
    return a:K2_GetActorLocation(), a
end

local function socket(key)
    local s = power.findSocket(tostring(key))
    if not (s and alive(s)) then fail("no such socket here: %s", tostring(key)) end
    return s
end

local function cableOf(key)
    for _, c in ipairs(native.all("ModulesConnectCable", BANNED)) do
        if alive(c) and power.keyOf(c) == key then return c end
    end
    fail("no such cable here: %s", tostring(key))
end

local function detector(pawn)
    local d = pawn:GetComponentByClass(class("/Script/Voyage.InteractiveDetectorPointerComponent"))
    if not alive(d) then fail("the player cannot use things now (in a vehicle?)") end
    return d
end

local function describe(c)
    local owner = c:GetOwner()
    if not alive(owner) then return nil end
    return { key = power.keyOf(owner), class = className(owner), part = name(c) }
end

local function hover(pawn)
    local h = detector(pawn):GetHoverReference()
    if h and alive(h) then return h, describe(h) end
end

-- How long the key is held for what is under the crosshair. That is often only the mesh
-- of the thing; the time is at its InteractiveObjectComponent.
local INTERACTIVE = "/Script/Voyage.InteractiveObjectComponent"
local function holdTime(h)
    local c = className(h) == "InteractiveObjectComponent" and h or h:GetOwner():GetComponentByClass(class(INTERACTIVE))
    return alive(c) and tonumber(c.RequiredHoldTime) or 0
end

local function asset(path)
    path = tostring(path or "")
    -- Without the name after the dot it is the package that is found, and the game crashes on one.
    if not path:find("%.[^/]*$") then path = path .. "." .. (path:match("[^/]+$") or "") end
    local o = StaticFindObject(path)
    if not alive(o) then
        pcall(LoadAsset, path)
        o = StaticFindObject(path)
    end
    if not alive(o) then fail("no such asset: %s", path) end
    return o
end
local function itemAt(path)
    local o = asset(path)
    if not o:IsA(class("/Script/Voyage.VoyageItem")) then fail("not an item: %s", tostring(path)) end
    return o
end

local function face(pc, from, to)
    local dx, dy, dz = to.X - from.X, to.Y - from.Y, to.Z - from.Z
    pc:SetControlRotation({ Pitch = math.deg(math.atan(dz, math.sqrt(dx * dx + dy * dy))), Yaw = math.deg(math.atan(dy, dx)), Roll = 0 })
end
local function eyes(pc) return pc.PlayerCameraManager:GetCameraLocation() end

-- The middle of a thing's solid parts and their half size. Its own place can be a corner:
-- a double door's is 4 m beside the door, in the wall.
local function middle(o)
    local c, x = {}, {}
    o:GetActorBounds(true, c, x, false)
    c, x = c.X and c or c.Origin, x.X and x or x.BoxExtent
    if not (c and x) or x.X + x.Y + x.Z == 0 then return o:K2_GetActorLocation(), { X = 0, Y = 0, Z = 0 } end
    return c, x
end

-- Where to look at a thing: its middle, at the height of the eyes as far as it goes.
local function front(o, from)
    local c, x = middle(o)
    return { X = c.X, Y = c.Y, Z = math.max(c.Z - x.Z, math.min(c.Z + x.Z, from.Z)) }
end

-- Worn or held by a player, or one of the game's spawners that go with the camera.
local function carried(o)
    for _ = 1, 8 do
        o = o:GetAttachParentActor()
        if not (o and alive(o)) then return false end
        local cls = className(o)
        if Coop.peers.idOf(o) or cls == "VoyageCameraFollowingActor" or cls:find("^BP_FirstPersonCharacter") then return true end
    end
    return false
end

-- Every saved object within radius metres, nearest first.
local function around(a)
    local pawn = me()
    local here = a.at and spot(a.at) or pawn:K2_GetActorLocation()
    local reach, out = (a.radius or 10) * 100, {}
    for _, pc in ipairs(native.all(PERSIST, BANNED)) do
        local o = alive(pc) and pc:GetOwner()
        if o and alive(o) and o:GetAddress() ~= pawn:GetAddress() and not Coop.peers.idOf(o) then
            local l = o:K2_GetActorLocation()
            local d = away(l, here)
            if d <= reach and (not a.class or className(o):lower():find(tostring(a.class):lower(), 1, true)) and not carried(o) then
                out[#out + 1] = { o = o, l = l, d = d }
            end
        end
    end
    table.sort(out, function(x, y) return x.d < y.d end)
    return out
end

-- At most a.limit rows (0: all), and how many there are.
local function rows(list, a, default, row)
    local most, out = a.limit or default, json.array({})
    for i, e in ipairs(list) do
        if most > 0 and i > most then break end
        out[i] = row(e)
    end
    return { found = #list, list = out }
end

-- What is there ------------------------------------------------------------------

function C.state()
    local pc = Coop.localPC()
    local pawn = alive(pc) and pc.Pawn
    local out = { role = Coop.lobby.role(), world = Coop.lobby.world(), slot = Coop.net.me, in_world = pawn and alive(pawn) or false }
    if not out.in_world then return finish(true, out) end
    local here, view = pawn:K2_GetActorLocation(), pc:GetControlRotation()
    out.at, out.yaw, out.pitch, out.body = xyz(here), angle(view.Yaw), angle(view.Pitch), className(pawn)
    local h, m = {}, {}
    -- A vehicle has no health of this kind.
    if pcall(function() return pawn:GetHealth(h, m) end) and tonumber(h.Health) then out.health, out.health_max = round(h.Health), round(m.MaxHealth) end
    local okH, _, seen = pcall(hover, pawn)
    out.looking_at = okH and seen or false
    out.inventory = json.array({})
    local inv = pc:GetInventoryComponent(PLAYER_INVENTORY)
    for _, e in ipairs(alive(inv) and inv:GetAllItems() or {}) do
        local okG, it = pcall(function() return e:get() end)
        it = (okG and it) or e
        if alive(it) then out.inventory[#out.inventory + 1] = { item = pathOf(it), count = inv:GetNumItems(it) } end
    end
    out.players = json.array({})
    for _, slot in ipairs(Coop.peers.ids()) do
        local l = Coop.peers.location(slot)
        out.players[#out.players + 1] = { slot = slot, at = l and xyz(l) or nil, metres = l and round(away(l, here) / 100) or nil }
    end
    finish(true, out)
end

function C.near(a)
    finish(true, rows(around(a), a, 40, function(e)
        local r = xyz(e.l)
        r.key, r.class, r.metres, r.yaw = power.keyOf(e.o), className(e.o), round(e.d / 100), round(e.o:K2_GetActorRotation().Yaw)
        return r
    end))
end

-- What the use key works on: a thing can have several parts.
function C.usable(a)
    local here, list = me():K2_GetActorLocation(), {}
    for _, c in ipairs(native.all("InteractiveObjectComponent", BANNED)) do
        if alive(c) and alive(c:GetOwner()) then
            local l = c:K2_GetComponentLocation()
            local d = away(l, here)
            if d <= (a.radius or 5) * 100 then list[#list + 1] = { c = c, l = l, d = d } end
        end
    end
    table.sort(list, function(x, y) return x.d < y.d end)
    finish(true, rows(list, a, 40, function(e)
        local r = describe(e.c)
        r.metres, r.hold = round(e.d / 100), round(e.c.RequiredHoldTime)
        return r
    end))
end

function C.sockets(a)
    local here, fits, list = me():K2_GetActorLocation(), a.fits and socket(a.fits), {}
    for _, s in ipairs(native.all("ModuleSocketComponent", BANNED)) do
        local o = alive(s) and s:GetOwner()
        -- Not the players' own sockets and what they carry.
        if o and alive(o) and not className(o):find("^BP_FirstPersonCharacter") and not Coop.peers.idOf(o) and not carried(o) then
            local l = s:K2_GetComponentLocation()
            local d = away(l, here)
            if d <= (a.radius or 10) * 100 and (not fits or s:GetAddress() ~= fits:GetAddress() and fits:IsValidConnection(s) == true) then
                local taken = s:IsSocketConnectedOrHasCable() == true
                if not (a.free and taken) then list[#list + 1] = { s = s, l = l, d = d, taken = taken } end
            end
        end
    end
    table.sort(list, function(x, y) return x.d < y.d end)
    finish(true, rows(list, a, 40, function(e)
        return { socket = power.socketKeyOf(e.s), class = className(e.s:GetOwner()), resource = e.s.Port.ResourceType, taken = e.taken, metres = round(e.d / 100) }
    end))
end

local function cableRow(c)
    local a, b = NP.plugsOf(c)
    return { key = power.keyOf(c), class = className(c), a = a, b = b, connected = c:IsConnected() == true }
end
function C.cables(a)
    local here, list = me():K2_GetActorLocation(), {}
    for _, c in ipairs(native.all("ModulesConnectCable", BANNED)) do
        if alive(c) then
            local d = away(c:K2_GetActorLocation(), here)
            if d <= (a.radius or 30) * 100 then list[#list + 1] = { c = c, d = d } end
        end
    end
    table.sort(list, function(x, y) return x.d < y.d end)
    finish(true, rows(list, a, 40, function(e) return cableRow(e.c) end))
end

-- Moving and looking -------------------------------------------------------------

-- The game's own teleport: waits until the ground there is loaded.
C["goto"] = function(a)
    local pawn, pc = onFoot()
    local to, thing = spot(a.at)
    local yaw = a.yaw or pc:GetControlRotation().Yaw
    -- Before the thing, not in it, and turned to it; without a side before the broad one.
    if thing then
        local c, x = middle(thing)
        local r = math.rad(a.side or (x.Y < x.X and 90 or 0))
        local dx, dy = math.cos(r), math.sin(r)
        local d = math.max(150, math.abs(dx) * x.X + math.abs(dy) * x.Y + 90)
        to, yaw = { X = c.X + d * dx, Y = c.Y + d * dy, Z = to.Z + 100 }, a.yaw or math.deg(r) + 180
    end
    local act = class("/Script/Voyage.Default__VoyageTeleportAsyncAction"):TeleportPlayerWhenLoaded(pawn, to,
        { Pitch = 0, Yaw = yaw, Roll = 0 }, 40.0, false)
    act:Activate()
    local t0, from = os.clock(), pawn:K2_GetActorLocation()
    from = { X = from.X, Y = from.Y, Z = from.Z }
    local function look()
        local l = me():K2_GetActorLocation()
        -- A short way is near the goal before it has begun.
        if away(l, to) < 300 and (away(l, from) > 20 or os.clock() - t0 > 1.5) then
            local _, pc2 = me()
            -- From the body: the camera is still at the old place.
            if thing and not a.yaw and alive(thing) then face(pc2, l, front(thing, l)) end
            return finish(true, { at = xyz(l) })
        end
        if os.clock() - t0 > 45 then fail("not arrived after 45 s, still at %.0f,%.0f,%.0f", l.X, l.Y, l.Z) end
        later(200, look)
    end
    look()
end

-- On foot, as with the W key; straight ahead, it does not look for a way.
function C.walk(a)
    local to, t0 = spot(a.at), os.clock()
    local near = (a.within or WALK_NEAR / 100) * 100
    local best, bestAt = math.huge, t0
    local function step()
        local pawn = onFoot()
        local l = pawn:K2_GetActorLocation()
        local dx, dy = to.X - l.X, to.Y - l.Y
        local d, t = math.sqrt(dx * dx + dy * dy), os.clock()
        if d <= near then return finish(true, { arrived = true, at = xyz(l) }) end
        if d < best - 10 then best, bestAt = d, t end
        if t - bestAt > WALK_STUCK then return finish(true, { arrived = false, at = xyz(l), left = round(d / 100) }) end
        pawn:AddMovementInput({ X = dx / d, Y = dy / d, Z = 0 }, 1.0, false)
        later(1, step)
    end
    step()
end

function C.look(a)
    local _, pc = me()
    if a.at then face(pc, eyes(pc), (spot(a.at))) else pc:SetControlRotation({ Pitch = a.pitch or 0, Yaw = a.yaw or pc:GetControlRotation().Yaw, Roll = 0 }) end
    -- The game looks under the crosshair once a frame.
    later(300, function()
        local _, seen = hover((me()))
        finish(true, { looking_at = seen or false })
    end)
end

-- Doing --------------------------------------------------------------------------

-- The use key on what is under the crosshair. With at the player turns there first and
-- nothing is pressed when something else is in the way.
function C.use(a)
    -- again: what to do when the game refuses, if there is another part to try.
    local function press(seen, h, again)
        local hold = math.max(a.hold or 0, holdTime(h) + 0.2)
        -- False: the game says it cannot be used now.
        local took = detector((me())):OnInteractStart(a.index or 0)
        if took ~= true and again then
            detector((me())):OnInteractRelease()
            return again()
        end
        later(hold * 1000, function()
            detector((me())):OnInteractRelease()
            finish(true, { used = seen, accepted = took == true })
        end)
    end
    if not a.at then
        local h, seen = hover((me()))
        if not h then fail("nothing to use under the crosshair (too far away?)") end
        return press(seen, h)
    end
    local _, o = spot(a.at)
    if not o then fail("use needs a key, not a place") end
    local aim
    for _, e in ipairs(o:K2_GetComponentsByClass(class(INTERACTIVE)) or {}) do
        local okG, c = pcall(function() return e:get() end)
        c = (okG and c) or e
        if alive(c) and (not a.part or name(c) == a.part) then aim = c break end
    end
    if not aim then fail("nothing to use on %s%s", a.at, a.part and " called " .. a.part or "") end
    -- Its own place is often inside the thing it sits on: a little around it as well.
    local l, want, tries, last = aim:K2_GetComponentLocation(), o:GetAddress(), 0, nil
    local _, pcNow = me()
    local f = front(o, eyes(pcNow))
    local offsets = { { 0, 0, 0 }, { 0, 0, 10 }, { 0, 0, -10 }, { 10, 0, 0 }, { -10, 0, 0 }, { 0, 10, 0 }, { 0, -10, 0 }, { 0, 0, 25 }, { 0, 0, -25 }, { 0, 0, 50 } }
    if not a.part then offsets[#offsets + 1] = { f.X - l.X, f.Y - l.Y, f.Z - l.Z } end
    local refused, no = {}, nil
    local function try()
        if tries > 0 then
            local h, seen = hover((me()))
            if h and h:GetOwner():GetAddress() == want then
                if not refused[seen.part] then
                    refused[seen.part], no = true, seen
                    return press(seen, h, try)
                end
                seen = nil
            end
            last = seen or last
        end
        tries = tries + 1
        local d = offsets[tries]
        if not d then
            if no then return finish(true, { used = no, accepted = false }) end
            if last then fail("something is in the way: %s %s; try another side (goto side=90, 180, 270)", last.class, last.key) end
            fail("nothing to use under the crosshair (too far away?)")
        end
        local _, pc2 = me()
        face(pc2, eyes(pc2), { X = l.X + d[1], Y = l.Y + d[2], Z = l.Z + d[3] })
        later(300, try)
    end
    try()
end

function C.give(a)
    local _, pc = me()
    local item = itemAt(a.item)
    local inv = pc:GetInventoryComponent(PLAYER_INVENTORY)
    local before = inv:GetNumItems(item)
    NP.receiveGive({ "give", nil, pathOf(item), a.count or 1 })
    finish(true, { before = before, now = inv:GetNumItems(item) })
end

-- Where and whether a thing can be built is the game's own preview's word: it is put up, the crosshair turned to the
-- place, and only a blue one is built, where it stands and on what it stands.
local function preview(item, where, yaw, want, go)
    local pawn, pc = me()
    local p = pawn.LocationFabricatorPlacementComponent
    if not (p and alive(p)) then fail("no blueprint can be placed from here") end
    local at = where and spot(where)
    if not at then
        local l, r = pawn:K2_GetActorLocation(), math.rad(pc:GetControlRotation().Yaw)
        at = { X = l.X + 250 * math.cos(r), Y = l.Y + 250 * math.sin(r), Z = l.Z - pawn.CapsuleComponent:GetScaledCapsuleHalfHeight() }
    end
    p:SetCurrentItem(item)
    p.Heading = yaw or 0
    face(pc, eyes(pc), at)
    later(700, function()
        p = me().LocationFabricatorPlacementComponent
        local blue, why, t, on = p.CanPlace == true, p.FailureReason:ToString(), p:K2_GetComponentToWorld(), p.AttachToComponent
        local l, q = t.Translation, t.Rotation
        l, q = { X = l.X, Y = l.Y, Z = l.Z }, { X = q.X, Y = q.Y, Z = q.Z, W = q.W }
        p:SetCurrentItem(nil)
        if not blue then fail("the blueprint is red here: %s", why ~= "" and why:gsub("%s+", " ") or "nothing to stand on") end
        local under = alive(on) and alive(on:GetOwner()) and power.keyOf(on:GetOwner()) or nil
        if want and under ~= want then fail("it would stand on %s, not on %s", tostring(under), want) end
        go(l, q, alive(on) and on or nil)
    end)
end

-- The blueprint by the game's own fabricator, and with finish (the default) the parts put in
-- and the building done at once. Free of charge.
local function build(item, finished, at, turn, on)
    local pawn = me()
    local factory = asset(FACTORY .. "_C")
    local made = native.follow(PERSIST)
    if not made then fail("build needs the mod's DLL") end
    native.made(made)
    local fab = native.first("VoyageEffectSubsystem"):Fabricate(pawn, item,
        { Translation = at, Rotation = turn, Scale3D = { X = 1, Y = 1, Z = 1 } }, on, factory)
    if not alive(fab) then fail("the game placed no blueprint") end
    local held = native.hold(fab)
    if finished == false then
        return later(1600, function()
            local f = native.held(held)
            if not f then fail("the blueprint is gone again") end
            finish(true, { key = power.keyOf(f), class = className(f) })
        end)
    end
    later(1600, function()
        local f = native.held(held)
        if not f then fail("the blueprint is gone again") end
        item.Components:ForEach(function(k, v) f.VoyageBaseInventory:AddItems({ [k:get()] = v:get() }, true, true, 0) end)
        f.VoyageFabricator.bIgnoreModuleRequirements = true
        f.VoyageFabricator.BuildSpeed = 0.05
        local blueprint, t0, thing = className(f), os.clock(), nil
        local function wait()
            f = native.held(held)
            if f then at = f:K2_GetActorLocation() end       -- on a boat under way it moves along
            for _, c in ipairs(native.made(made)) do
                local o = alive(c) and c:GetOwner()
                if not thing and o and alive(o) and className(o) ~= blueprint and not alive(o:GetParentActor()) and away(o:K2_GetActorLocation(), at) < 200 then thing = native.hold(o) end
            end
            local works = f and f.VoyageFabricator
            if works and works:IsFabricating() and works.ProgressTimerRemaining > 0.2 then works.ProgressTimerRemaining = 0.1 end
            if thing and (not works or #works.ItemQueue == 0) then
                return later(400, function()
                    local left = native.held(held)
                    if left then persist.destroy(left) end
                    local since = os.clock()
                    -- In a session it gets its key for all games (ih..., ig<slot>x...) a moment later.
                    local function named()
                        local o = native.held(thing)
                        if not o then fail("built, and gone again") end
                        local key = power.keyOf(o)
                        if Coop.net.me and not key:find("^i%a") and os.clock() - since < 5 then return later(100, named) end
                        finish(true, { key = key, class = className(o), at = xyz(o:K2_GetActorLocation()) })
                    end
                    named()
                end)
            end
            if os.clock() - t0 > 10 then
                -- The game waits with a blueprint that something stands in.
                if f then persist.destroy(f) end
                fail("not built after 10 s, blueprint removed; something in the way at %.0f,%.0f,%.0f?", at.X, at.Y, at.Z)
            end
            later(60, wait)
        end
        wait()
    end)
end

function C.build(a)
    local item = itemAt(a.item)
    preview(item, a.at, a.yaw, a.on, function(...) build(item, a.finish, ...) end)
end

-- The game's own call for it.
function C.dismantle(a)
    local _, pc = me()
    local o = find(tostring(a.key))
    -- What the tool in the hand calls once it is through (BP_ToolAbility_Maintenance_Dismantle,
    -- BP_Weapon_Petrol_Grinder). The library's DismantleDestructible is the cheat menu's alone
    -- and leaves things behind that no tool does.
    local kind = a.tool == "petrol" and "To_Parts" or "Dismantler"
    local factory = asset(("/Game/Blueprints/Fabrication/BP_Physical_Recycler_Factory_%s.BP_Physical_Recycler_Factory_%s_C"):format(kind, kind))
    local effects = native.first("VoyageEffectSubsystem")
    if class("/Script/Voyage.Default__VoyageGameplayBlueprintFunctionLibrary"):CanDismantleDestructible(pc, o) ~= true
        or effects:CanRecycle(o, nil, pc, factory) ~= true then fail("the game does not let this be taken apart: %s", a.key) end
    effects:Recycle(o, nil, pc, factory)
    later(1500, function() finish(true, { gone = not pcall(find, tostring(a.key)) }) end)
end

-- Cables: the ways tried in two copies of the game on 2026-12-19 -------------------

local function toSocket(s)
    local pawn, l = onFoot(), s:K2_GetComponentLocation()
    for _, o in ipairs({ { 80, 80, 60 }, { -80, 80, 60 }, { 80, -80, 60 }, { -80, -80, 60 }, { 0, 0, 200 }, { 200, 0, 100 }, { -200, 0, 100 }, { 0, 200, 100 }, { 0, -200, 100 } }) do
        -- False where something stands.
        if pawn:K2_TeleportTo({ X = l.X + o[1], Y = l.Y + o[2], Z = l.Z + o[3] }, pawn:K2_GetActorRotation()) then return end
    end
    fail("no room to stand at the socket")
end

-- Segments for the way, as the game lays them (20 cm each) with a quarter to spare.
local function longEnough(c, from, to, side)
    local need = math.ceil((away(from:K2_GetComponentLocation(), to:K2_GetComponentLocation()) * 1.25 - c.Cable.CableLength) / 20)
    if need > 0 then c:AddSegments(side, need) end
end

function C.cable(a)
    local sa, sb = socket(a.a), socket(a.b)
    if sa:IsSocketConnectedOrHasCable() ~= false or sb:IsSocketConnectedOrHasCable() ~= false then fail("a socket is taken") end
    if sa:IsValidConnection(sb) ~= true then fail("these two sockets do not fit") end
    local kind = "BP_ModuleCable_" .. tostring(a.kind or "Electric")
    local cls = asset("/Game/Blueprints/Cables/" .. kind .. "." .. kind .. "_C")
    toSocket(sa)
    later(500, function()
        local l = socket(a.a):K2_GetComponentLocation()
        local c = class("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):SpawnRuntimeActorFromClass(me():GetWorld(), cls,
            { Translation = { X = l.X, Y = l.Y, Z = l.Z + 30 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, { Value = 0 }, nil, nil)
        if not alive(c) then fail("the game made no cable") end
        local held = native.hold(c)
        local function cable() return native.held(held) or fail("the cable is gone again") end
        later(300, function()
            if not NP.plugFirst(cable(), socket(a.a), socket(a.b), 1) then fail("the first end did not go in") end
            longEnough(cable(), socket(a.a), socket(a.b), 1)
            later(1500, function()
                socket(a.a):SetCableConnection(socket(a.b), 2)
                finish(true, cableRow(cable()))
            end)
        end)
    end)
end

-- One end out; "end" is a or b.
function C.unplug(a)
    local pa, pb = NP.plugsOf(cableOf(a.key))
    local key = a["end"] == "a" and pa or a["end"] == "b" and pb or fail("end is a or b")
    if key == "-" then fail("that end is out already") end
    toSocket(socket(key))
    later(500, function()
        class("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):DisconnectCableFromSocket(socket(key), false)
        finish(true, cableRow(cableOf(a.key)))
    end)
end

-- The loose end of a cable with one end in.
function C.plug(a)
    local pa, pb = NP.plugsOf(cableOf(a.key))
    if (pa == "-") == (pb == "-") then fail("plug needs a cable with one end in") end
    toSocket(socket(a.socket))
    later(500, function()
        local c, to, holds = cableOf(a.key), socket(a.socket), socket(pa ~= "-" and pa or pb)
        if to:IsSocketConnectedOrHasCable() ~= false then fail("the socket is taken") end
        if holds:IsValidConnection(to) ~= true then fail("these two sockets do not fit") end
        longEnough(c, holds, to, pa ~= "-" and 1 or 0)
        holds:SetCableConnection(to, pa ~= "-" and 2 or 1)
        finish(true, cableRow(cableOf(a.key)))
    end)
end

-- The session --------------------------------------------------------------------

-- To the other players; the own screen does not show it.
function C.chat(a)
    local chat = require("chat")
    local text = chat.clean(tostring(a.text or ""))
    if not text then fail("text is missing") end
    if not Coop.net.me then fail("not in a session") end
    Coop.net.send("chat", chat.pack(text))
    finish(true, { said = text })
end

function C.save()
    local lobby = Coop.lobby
    if lobby.role() ~= "host" then fail("only the host saves") end
    if not lobby.saveNow(lobby.home()) then fail("the mod does not save now") end
    local function wait()
        if lobby.saveResult == "saving" then return later(300, wait) end
        if lobby.saveResult ~= "saved" then fail("not saved: %s", tostring(lobby.saveResult)) end
        finish(true, { saved = lobby.home() })
    end
    wait()
end

-- rig.py start only: from the title screen into a world.
function C.host(a)
    local gi = require("UEHelpers").GetGameInstance()
    if gi:GetCurrentState():ToString() == "Welcome" then
        gi:RequestPrimaryLocalPlayerLogin(false)
        gi:GotoState(FName("MainMenu"))
    end
    later(3000, function() finish(true, { hosting = Coop.lobby.host(a.world, "lan") }) end)
end
function C.join(a) finish(true, { joining = Coop.lobby.joinIp(a.address) }) end

-- A Lua file of your own: what it returns is the answer. RIG.C has the commands' helpers.
-- One that takes time returns RIG.C.answer and calls it with the value once it has it,
-- from a RIG.C.later(ms, fn).
function C.lua(a)
    local fn, err = load(a.code, "=" .. (a.file or "lua"))
    if not fn then fail("%s", err) end
    local v = fn(RIG)
    if v == RIG.C.answer then return end
    finish(true, type(v) == "table" and v or v ~= nil and tostring(v) or nil)
end

RIG.C = { me = me, find = find, spot = spot, socket = socket, cable = cableOf, around = around, key = power.keyOf,
    hover = hover, detector = detector, later = later, answer = function(v) finish(true, v) end }
function RIG.run(no, command, text)
    id = no
    guard(function()
        local a = json.decode(text)
        if not C[command] then fail("no such command: %s", command) end
        Coop.wait((a.timeout or 60) * 1000)
        C[command](a)
    end)
end
