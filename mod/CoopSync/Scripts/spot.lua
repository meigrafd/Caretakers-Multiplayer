-- The guest's last place (user 2026-12-08). A guest loads the host's save,
-- made just before it was sent, so it always started where the host stood.
-- Now the guest keeps where it last stood on its own feet in a file per host
-- and world on its own computer (state.json, store.lua), and is put back
-- there once its world has settled, while the loading view still covers it.
-- On a boat the place is kept on the boat (its key and the place in the
-- boat's own frame) and the guest is put back on that boat wherever it lies
-- now: started beside the host, a guest whose boat lay far away had no way
-- back to it (user 2026-12-08). A line "boat" from an older build has no
-- place: with one boat in the world the guest goes on its deck, else beside
-- the host. Only a guest that already stands on its place (SAME, less than a
-- step) is left where it is. Until 0.3.35 every place within 10 m of the
-- start was left alone, with no reason given: a guest who had stood on a
-- battery 3.6 m beside the host's place and 1.9 m above it started at the
-- host's feet (report 20261219-215742, "kept place 365 cm away, staying").
-- The boat may come in a little after the world has settled: it is looked
-- for up to BOAT_WAIT s. A boat far from the host is not loaded at all where
-- the guest starts: the guest goes to where the boat lies in the save this
-- world was loaded from (native.savePlace), is held there until the boat has
-- loaded around it (up to BOAT_AFTER s), and is set on its deck, all under the
-- loading view. Until 2027-01-02 it went to where the boat had lain when the
-- place was kept: a boat the others had sailed off with since was not there,
-- the guest fell into the sea three times, came back beside the host, and that
-- place was kept instead (rig). That old place is for a game without the DLL.
-- The ground at the place may stream in after the move: a guest that falls
-- more than FALL cm below it within WATCH s is put back (TRIES times).
-- On a boat that sails the place sails too: the game holds a character that
-- has just been moved in the air until the world around it is there (read in
-- a guest's log: 6 s at one point), and the boat left from under it; let go,
-- the guest fell into the sea 50 m behind, was put back three times to where
-- the boat had been, and then to where the host had stood when the save was
-- made (report 20261218-212916). So while the watch runs the place is where
-- it is on the boat now, and a guest not standing yet who is more than DRIFT
-- cm beside it is carried along (its own height kept, so it still comes
-- down). DRIFT: less than a step, more than what a turn of the boat moves a
-- standing player in a tick.
-- Kept too: where the player swims (a guest who left 120 m under water started
-- on the boat 3.3 km away, its last place on foot, report 20261218-045556), and
-- where it sits at a wheel or in a seat (who walked up to the runner and drove
-- it off started where it had got in). In the air, in a seat as well, the last
-- place before it stays.
local M = {}
local log = require("log")
local store = require("store")

local SAVE_SECONDS = 5
local SAME = 50
local LIFT = 50
local WATCH, FALL, TRIES = 15, 600, 3
local DRIFT = 50
local MOVE_WALKING, MOVE_NAVWALKING, MOVE_SWIMMING = 1, 2, 4
local ABOVE, GROUND = 400, 300      -- cm over the boat's place while it loads; under a seat, to count as the ground
local BOAT_WAIT, BOAT_AFTER = 10, 30
local KML = "/Script/Engine.Default__KismetMathLibrary"

local localPC, lobby, props
local S = { done = false, lastSave = -100, watch = nil, last = nil, since = nil, after = nil, away = nil, body = nil }

-- The keys of this host world: by the host's name and by the way in (lobby.lua),
-- the place is kept under both. The name's is read first: every way in writes it,
-- the other one is as old as the last time the player came that way.
local function keys()
    local out = {}
    local n = lobby.guestNameKey and lobby.guestNameKey()
    if n then out[#out + 1] = n end
    local k = lobby.guestKey()
    if k then out[#out + 1] = k end
    return out
end

-- A place from a line: "x y z yaw", "boat <key> x y z yaw wx wy wz" (on the
-- boat, in its frame, and where that was in the world) or the older "boat".
local function fromLine(line)
    if line == "boat" then return { boat = true } end
    local key, rest = (line or ""):match("^boat (%S+) (.+)$")
    local n = {}
    for v in (rest or ""):gmatch("%S+") do n[#n + 1] = tonumber(v) end
    if key and #n >= 4 and n[1] and n[2] and n[3] and n[4] then
        local at = { boat = key, X = n[1], Y = n[2], Z = n[3], yaw = n[4] }
        if n[5] and n[6] and n[7] then at.world = { X = n[5], Y = n[6], Z = n[7], yaw = 0 } end
        return at
    end
    local x, y, z, yaw = (line or ""):match("^(%S+) (%S+) (%S+) (%S+)$")
    x, y, z, yaw = tonumber(x), tonumber(y), tonumber(z), tonumber(yaw)
    if x and y and z and yaw then return { X = x, Y = y, Z = z, yaw = yaw } end
    return nil
end

-- In state.json ("guestPositions", store.lua): { x, y, z, yaw } in the world,
-- or on a boat { boat = key, x, y, z, yaw in the boat's frame, world = { x, y, z } };
-- { boat = true } is the older "boat" line. swim = true: in the water.
local function toEntry(at)
    if at.boat == true then return { boat = true } end
    local e = { x = at.X, y = at.Y, z = at.Z, yaw = at.yaw, boat = at.boat, swim = at.swim }
    if at.world then e.world = { x = at.world.X, y = at.world.Y, z = at.world.Z } end
    return e
end

local function num(v) return type(v) == "number" and v or nil end

local function fromEntry(e)
    if type(e) ~= "table" then return nil end
    if e.boat == true then return { boat = true } end
    local x, y, z, yaw = num(e.x), num(e.y), num(e.z), num(e.yaw)
    if not (x and y and z and yaw) then return nil end
    local at = { X = x, Y = y, Z = z, yaw = yaw, swim = e.swim == true or nil }
    if type(e.boat) == "string" then
        at.boat = e.boat
        local w = type(e.world) == "table" and e.world
        if w and num(w.x) and num(w.y) and num(w.z) then at.world = { X = w.x, Y = w.y, Z = w.z, yaw = 0 } end
    end
    return at
end

-- The kept place, nil when there is none.
local function read()
    for _, k in ipairs(keys()) do
        -- Until 0.3.27 a file per host world; until 0.3.30 the key by the
        -- host's name was spelled namn_ (store.oldKey). The old spelling
        -- first, so what is kept under the new one counts.
        local old = store.oldKey(k)
        for _, name in ipairs({ old or k, old and k or nil }) do
            store.migrate("plats_" .. name .. ".txt", function(s)
                local at = fromLine(s:match("[^\r\n]*"))
                if at then store.setIn("guestPositions", k, toEntry(at)) end
            end)
        end
        if old and store.getIn("guestPositions", old) ~= nil then
            if store.getIn("guestPositions", k) == nil then store.setIn("guestPositions", k, store.getIn("guestPositions", old)) end
            store.setIn("guestPositions", old, nil)
        end
        local at = fromEntry(store.getIn("guestPositions", k))
        if at then return at end
    end
    return nil
end

local function round(v) return math.floor(v + 0.5) end

local function write(at)
    for _, t in ipairs({ at, at.world }) do
        for k, v in pairs(t) do if type(v) == "number" then t[k] = round(v) end end
    end
    local l, a, b = S.last, at.world or {}, S.last and S.last.world or {}
    if l and l.X == at.X and l.Y == at.Y and l.Z == at.Z and l.yaw == at.yaw and l.boat == at.boat and l.swim == at.swim
        and a.X == b.X and a.Y == b.Y and a.Z == b.Z then return end
    local all = store.get("guestPositions")
    if type(all) ~= "table" then all = {} end
    for _, k in ipairs(keys()) do all[k] = toEntry(at) end
    store.set("guestPositions", all)
    S.last = at
end

local function pawnOf()
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return nil end
    -- In a vehicle the pawn is the vehicle (inv.lua).
    if not p:IsA(StaticFindObject("/Script/Engine.Character")) then return nil end
    return p
end

local function guest() return lobby.role() == "guest" and lobby.guestKey() ~= nil end

local function moveTo(p, at)
    p:K2_TeleportTo({ X = at.X, Y = at.Y, Z = at.Z + LIFT }, Rot(0, at.yaw, 0))
end

-- The deck under the middle of a boat, for an older "boat" line: one trace
-- down from above the boat's bounds.
local function deckOf(b)
    local o, e = {}, {}
    b:GetActorBounds(true, o, e, false)
    local c, x = (o.X and o) or o.Origin, (e.X and e) or e.BoxExtent
    local out = {}
    local col = { R = 0, G = 0, B = 0, A = 0 }
    local hit = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(b,
        { X = c.X, Y = c.Y, Z = c.Z + x.Z + 300 }, { X = c.X, Y = c.Y, Z = c.Z - x.Z }, 0, false, {}, 0, out, true, col, col, 0)
    if hit ~= true then return nil end
    local h = out.OutHit or out
    local l = h.Location or h.ImpactPoint
    return l and { X = l.X, Y = l.Y, Z = l.Z + 100, yaw = b:K2_GetActorRotation().Yaw }
end

-- The place on the boat the line names, in the world as the boat lies now;
-- nil while the boat is not there (yet); false when none will be.
local function onBoatNow(at)
    local boat = require("boat")
    if at.boat == true then
        local only, n = nil, 0
        for _, b in pairs(boat.list()) do only, n = b, n + 1 end
        if n ~= 1 then return n == 0 and nil or false end
        return deckOf(only) or false
    end
    local b = boat.find(at.boat)
    if not b then return nil end
    local l = StaticFindObject(KML):TransformLocation(b:GetTransform(), { X = at.X, Y = at.Y, Z = at.Z })
    return { X = l.X, Y = l.Y, Z = l.Z, yaw = b:K2_GetActorRotation().Yaw + at.yaw }
end

-- Where the world's save has the boat: there it loads, and nowhere else.
local function savedPlace(key)
    local id = type(key) == "string" and math.tointeger(tonumber(key:match("^id(%-?%d+)$")))
    local native = require("native")
    local sub = id and native.first("VoyagePersistentSubsystem")
    return sub and native.savePlace(sub, id)
end

-- true when done (moved or left), false to try again on a later tick.
local function restore(p, now)
    local at = read()
    if at == nil then log.debug("place: nothing kept, starting at the host") return true end
    -- Where the game put us, beside the host: the way back when the kept place
    -- has no ground (see watchTick).
    local start = p:K2_GetActorLocation()
    S.home = S.home or { X = start.X, Y = start.Y, Z = start.Z, yaw = p:K2_GetActorRotation().Yaw }
    if at.boat then
        local place = onBoatNow(at)
        local away = S.away
        if place == nil and away and now <= away["until"] then
            if start.Z < away.at.Z - FALL then moveTo(p, away.at) end
            require("boat").rescan()
            return false
        end
        if place == nil and not away then
            local l = savedPlace(at.boat)
            if not l and now - S.since < BOAT_WAIT then return false end
            l = l and { X = l.X, Y = l.Y, Z = l.Z + ABOVE, yaw = 0 } or at.world
            if l then
                S.away = { at = l, ["until"] = now + BOAT_AFTER }
                moveTo(p, l)
                log("place: the boat is not loaded here, going to its place %.0f %.0f %.0f", l.X, l.Y, l.Z)
                return false
            end
        end
        if not place then
            if away then moveTo(p, S.home) end
            log.warn("place: last on a boat that is not here, starting at the host")
            return true
        end
        moveTo(p, place)
        S.watch = { at = place, ["until"] = now + WATCH, tries = 0, boat = at }
        log("place: back on the boat at %.0f %.0f %.0f", place.X, place.Y, place.Z)
        return true
    end
    local l = p:K2_GetActorLocation()
    local d = math.sqrt((l.X - at.X) ^ 2 + (l.Y - at.Y) ^ 2 + (l.Z - at.Z) ^ 2)
    if d < SAME then log.debug("place: standing on the kept place (%.0f cm away), staying", d) return true end
    moveTo(p, at)
    S.watch = { at = at, ["until"] = now + WATCH, tries = 0, swim = at.swim }
    log("place: back to %.0f %.0f %.0f (%.0f m from the host's place)", at.X, at.Y, at.Z, d / 100)
    return true
end

local function watchTick(p, now)
    local w = S.watch
    if now > w["until"] then S.watch = nil return end
    local l = p:K2_GetActorLocation()
    if w.boat then
        -- Where the place is on the boat now (see the top).
        local okP, place = pcall(onBoatNow, w.boat)
        if okP and place then w.at = place end
    end
    if l.Z >= w.at.Z - FALL then
        -- Standing at the place: the ground is there, and a fall after that
        -- is the player's own. A guest who jumped down from its place soon
        -- after it was put there was put back twice (user 2026-12-08).
        local okM, mode = pcall(function() return p.CharacterMovement.MovementMode end)
        if okM and (mode == MOVE_WALKING or mode == MOVE_NAVWALKING or w.swim and mode == MOVE_SWIMMING) then
            S.watch = nil
            if w.carried then
                log("place: standing on the boat, carried along with the boat %d times, %.0f cm in all", w.carried, w.far)
            else
                log.debug("spot: standing on the ground, the watch ends")
            end
        elseif w.boat then
            local d = math.sqrt((l.X - w.at.X) ^ 2 + (l.Y - w.at.Y) ^ 2)
            if d > DRIFT then
                p:K2_TeleportTo({ X = w.at.X, Y = w.at.Y, Z = math.max(l.Z, w.at.Z) }, p:K2_GetActorRotation())
                w.carried, w.far = (w.carried or 0) + 1, (w.far or 0) + d
            end
        end
        return
    end
    if w.tries >= TRIES then
        S.watch = nil
        -- Kept out at sea where a boat lay when the host's game crashed, the place was
        -- open water after the host loaded its save: the guest swam 1 km from the boat,
        -- and was put there again after the world was fetched anew (user 2026-12-10).
        -- Back beside the host instead, and that place is kept from now on.
        local home = S.home
        if home then
            moveTo(p, home)
            S.last = nil
            write({ X = home.X, Y = home.Y, Z = home.Z, yaw = home.yaw or 0 })
            log("place: fell through %d times, back beside the host at %.0f %.0f %.0f", w.tries, home.X, home.Y, home.Z)
        else
            log.warn("place: fell through %d times, giving up", w.tries)
        end
        return
    end
    w.tries = w.tries + 1
    w["until"] = now + WATCH
    moveTo(p, w.at)
    log("place: fell to %.0f below the place, moved back (%d)", l.Z, w.tries)
end

-- Is there something to stand on right under a seat?
local function grounded(p, l)
    local col = { R = 0, G = 0, B = 0, A = 0 }
    return StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(p, { X = l.X, Y = l.Y, Z = l.Z },
        { X = l.X, Y = l.Y, Z = l.Z - GROUND }, 0, false, { localPC().Pawn }, 0, {}, true, col, col, 0) == true
end

-- The place now, or nil when nothing should be written. seated: p is the body
-- of a player whose pawn is the boat or vehicle it sits in.
local function current(p, seated)
    local okD, dead = pcall(function()
        return p:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageSurvivalComponent")):IsDead()
    end)
    if okD and dead then return nil end
    local mode = p.CharacterMovement.MovementMode
    local swim = mode == MOVE_SWIMMING or nil
    if not (seated or swim or mode == MOVE_WALKING or mode == MOVE_NAVWALKING) then return nil end
    local l = p:K2_GetActorLocation()
    local b = props.boatAt(l)
    if b then
        M.lastBoat = require("boat").keyOf(b)
        local r = StaticFindObject(KML):InverseTransformLocation(b:GetTransform(), l)
        return { boat = M.lastBoat, X = r.X, Y = r.Y, Z = r.Z, yaw = p:K2_GetActorRotation().Yaw - b:K2_GetActorRotation().Yaw,
            world = { X = l.X, Y = l.Y, Z = l.Z } }
    end
    if seated and not grounded(p, l) then return nil end
    return { X = l.X, Y = l.Y, Z = l.Z, yaw = p:K2_GetActorRotation().Yaw, swim = swim }
end

local function save()
    local native = require("native")
    local p = pawnOf()
    local seated = not p
    if p then S.body = native.hold(p) else p = native.held(S.body) end
    local at = p and current(p, seated)
    if not at then return false end
    write(at)
    return true
end

function M.init(logFn, localPCFn, lobbyModule, io, propsModule)
    log, localPC, lobby, props = log.of(logFn), localPCFn, lobbyModule, propsModule
    if io then store.init(io, logFn) end
end

-- On the mod tick once the world has settled.
function M.tick(now)
    local g = guest()
    if not (g or S.after or S.watch) then return end
    local p = pawnOf()
    if g and not S.done then
        if not p then return end
        S.since = S.since or now
        local ok, res = pcall(restore, p, now)
        if not ok then log.error("place error: %s", tostring(res)) end
        if not ok or res then S.done, S.lastSave = true, now end
        return
    end
    if (S.after or S.watch) and not p then return end
    -- Sent aboard (M.board): on its deck once it has loaded.
    if S.after then
        local a = S.after
        a["until"] = a["until"] or now + BOAT_AFTER
        local okB, place = pcall(onBoatNow, a.at)
        if okB and place then
            S.after = nil
            moveTo(p, place)
            S.watch = { at = place, ["until"] = now + WATCH, tries = 0, boat = a.at }
            log("place: back on the boat at %.0f %.0f %.0f", place.X, place.Y, place.Z)
        elseif not okB or now > a["until"] then
            S.after = nil
            log("place: the boat did not come, staying here")
        end
    end
    if S.watch then
        local ok, err = pcall(watchTick, p, now)
        if not ok then S.watch = nil log.error("place error: %s", tostring(err)) end
        return
    end
    if not g or S.after or now - S.lastSave < SAVE_SECONDS then return end
    S.lastSave = now
    local ok, err = pcall(save)
    if not ok then log.error("place error while saving: %s", tostring(err)) end
end

-- The guest is where it should be (put back, or nothing to do): its place
-- may go out to the others and the loading view may go (main.lua).
function M.ready()
    if not (lobby and localPC) or not guest() then return true end
    return S.done
end

-- resync.lua: this player, host or guest, goes onto the deck of a boat as soon
-- as it is here. 350 above its origin and the LIFT: the height death.lua sets
-- a player down from. at: a place in the boat's frame instead.
function M.board(key, at)
    at = at or { X = 0, Y = 0, Z = 350 }
    S.watch, S.after = nil, { at = { boat = key, X = at.X, Y = at.Y, Z = at.Z, yaw = 0 } }
end

-- death.lua has set this player down at l, at a friend: on a boat it stays on
-- it while the game holds it in the air (see the top). Revived at a friend who
-- sailed 1.5 km away, the host was left behind in the sea (rig 2027-01-02).
function M.aboard(l)
    local b = props.boatAt(l)
    if not b then return end
    local r = StaticFindObject(KML):InverseTransformLocation(b:GetTransform(), l)
    M.board(require("boat").keyOf(b), { X = r.X, Y = r.Y, Z = r.Z - LIFT })
end

-- resync.lua, right before it fetches the world: the guest starts on the deck
-- of this boat, which lies at world.
function M.startOn(key, world)
    write({ boat = key, X = 0, Y = 0, Z = 350, yaw = 0, world = { X = world.X, Y = world.Y, Z = world.Z + 350 } })
    -- Not overwritten by the flush on the way out.
    S.done, S.since, S.watch, S.after = false, nil, nil, nil
end

-- Written at once when the guest is about to leave (inv.flush's moments).
function M.flush(why)
    if not (lobby and localPC and guest() and S.done) or S.watch then return false end
    local ok, r = pcall(save)
    if not ok then log.error("place error before %s: %s", tostring(why), tostring(r)) return false end
    return r
end

function M.reset()
    S.done, S.lastSave, S.watch, S.last, S.since, S.after, S.home, S.away, S.body = false, -100, nil, nil, nil, nil, nil, nil, nil
end

return M
