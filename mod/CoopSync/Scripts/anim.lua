-- The other player's locomotion on the puppet. The puppet cannot run the
-- player's anim blueprint (ABP_Manny_New froze without a pawn owner,
-- 2026-11-18), so the sender reads that blueprint's variables off its own
-- character and the puppet plays the same blend spaces and sequences the
-- blueprint uses, with the same inputs (speed in the character's frame / 2).
local M = {}
local log = require("log")
local assets = require("assets")
local net

local DIR = "/Game/Characters/Mannequins/Animations/"
local ASSETS = {
    move = DIR .. "BS_Movement.BS_Movement",
    crouch = DIR .. "BS_Crouch.BS_Crouch",
    swim = DIR .. "BS_Swimming.BS_Swimming",
    dive = DIR .. "BS_Diving_Slow.BS_Diving_Slow",
    diveFast = DIR .. "BS_Diving.BS_Diving",
    sprint = "/Game/Animations/UTA/AnimSeq_Traversal_Movement_Sprint.AnimSeq_Traversal_Movement_Sprint",
    fall = DIR .. "Manny/MM_Fall_Loop.MM_Fall_Loop",
    ladderUp = "/Game/Animations/UTA/AnimSeq_Traversal_Ladder_Climb_Up_Loop.AnimSeq_Traversal_Ladder_Climb_Up_Loop",
    ladderDown = "/Game/Animations/UTA/AnimSeq_Traversal_Ladder_Slide_Down_Loop.AnimSeq_Traversal_Ladder_Slide_Down_Loop",
    aim = "/Game/Animations/Rifle/AS_Rifle_Aim.AS_Rifle_Aim",
    craft = "/Game/Animations/Crafting/AnimationSequence_Survival_Build_Crafting_GenericMovements_Loop.AnimationSequence_Survival_Build_Crafting_GenericMovements_Loop",
    -- The game's seated idle (jet ski); the puppet stood upright in the gyro seat (user 2026-12-01).
    seated = DIR .. "Manny/MM_Jetski_Idle.MM_Jetski_Idle",
}
-- Set by main: the receiving state (M.newState) of the player in a slot, so
-- "anim" and "amon" messages reach the right puppet.
M.stateOf = function() return nil end
-- The blueprint lays the crafting arms over the body by CraftWeight; one
-- sequence at a time can only show them standing still.
local CRAFT_WEIGHT, CRAFT_STILL = 0.3, 30
local BLEND = { move = true, crouch = true, swim = true, dive = true, diveFast = true }
local LADDER_RATE_REF = 100

-- The clock the pos stamps are on (main.lua's realTime, os.clock unless the
-- caller passes its own): an amon carries it too, so the puppet plays the
-- montage when its body is shown at that moment.
local realTime = os.clock

function M.init(netModule, logFn, realTimeFn)
    net, log = netModule, log.of(logFn)
    realTime = realTimeFn or os.clock
end

-- Sending: the gait goes with every pos line (M.fields, stamped like the
-- position). A separate "anim" line said the same up to 10 times a second,
-- reliable and relayed to every player, and every receiver dropped it while
-- pos lines came (P15); it is no longer sent. Only montages (amon) are.
local gearMod

local function flagsOf(ai)
    local f = ""
    if ai.Sprinting then f = f .. "S" end
    if ai.IsCrouching then f = f .. "C" end
    if ai.IsFalling then f = f .. "F" end
    if ai.IsSwimming then f = f .. "W" end
    if ai.IsDiving then f = f .. "D" end
    if ai.IsClimbingLadder then f = f .. "L" end
    if not ai.IsAlive then f = f .. "X" end
    if (ai.CraftWeight or 0) > CRAFT_WEIGHT then f = f .. "B" end
    -- A weapon in the hand (gear.lua sees it at the hand bone).
    if not gearMod then
        local okG, gear = pcall(require, "gear")
        gearMod = okG and gear or nil
    end
    if gearMod and gearMod.weaponInHand then f = f .. "G" end
    return f == "" and "-" or f
end

-- Actions (crowbar and fist swings, scanner, mantling) are montages on the
-- player's anim instance. Sent once per start; a swing repeated before the
-- last one ended shows as the position jumping back.
local lastMontage, lastMontagePos = nil, 0

local function sendMontage(ai)
    local m = ai:GetCurrentActiveMontage()
    if not (m and m:IsValid()) then
        lastMontage = nil
        return
    end
    local name = m:GetFullName():match("%S+%s+(%S+)")
    local pos = ai:Montage_GetPosition(m)
    if name ~= lastMontage or pos < lastMontagePos - 0.05 then
        -- Stamped like pos: the others play it on the puppet's own timeline
        -- (an older mod reads only the path).
        net.send("amon", name, string.format("%.3f", realTime()))
    end
    lastMontage, lastMontagePos = name, pos
end

-- The same state for the pos message (30 a second, stamped with the sender's
-- clock), so the puppet changes gait with the body and not ahead of it.
-- The anim instance comes last, for M.send (one lookup per frame, not two).
-- "-0" is written "0": the pos line goes out only when something in it
-- changed (gate.lua), and a speed wobbling around 0 is no change.
local function whole(v)
    local s = string.format("%.0f", v or 0)
    return s == "-0" and "0" or s
end

-- The own anim instance, kept for the body it was read from (P25): two game
-- calls per send fewer. Looked up again when the body changes, when it is no
-- longer valid, and every AI_REFRESH s (the game may swap the anim class).
local AI_REFRESH = 1
local cur = { addr = nil, ai = nil, at = -100 }

-- addr: the body's address when the caller has it, else it is read here.
local function ownAnimInstance(pawn, addr)
    addr = addr or pawn:GetAddress()
    local c = cur
    local t = os.clock()
    if c.ai and c.addr == addr and t - c.at < AI_REFRESH and c.ai:IsValid() then return c.ai end
    local ai = pawn.Mesh:GetAnimInstance()
    if not (ai and ai:IsValid()) then
        c.ai = nil
        return nil
    end
    c.addr, c.ai, c.at = addr, ai, t
    return ai
end

function M.fields(pawn, addr)
    local ai = ownAnimInstance(pawn, addr)
    if not ai then return nil end
    return whole(ai.GroundSpeedForward), whole(ai.GroundSpeedRight), whole(ai.GroundSpeedUp), flagsOf(ai),
        whole(ai.ClimbLadderSpeed), ai
end

-- ai: the anim instance M.fields read this frame, or nil to look it up here.
function M.send(pawn, ai)
    if not ai then
        local okM, ai0 = pcall(function() return pawn.Mesh:GetAnimInstance() end)
        ai = okM and ai0 or nil
    end
    if ai and ai:IsValid() then
        local ok, err = pcall(sendMontage, ai)
        if not ok then log.error("assembly error: %s", tostring(err)) end
    end
end

-- Receiving and playing. One state per other player (peers.lua keeps it with
-- the puppet): until 0.2.29 these were single variables for the one puppet.
--   want           latest received state
--   playing        asset key playing on the puppet
--   blend          eased blend space position
--   action         montage path waiting to be played on the puppet
--   actionAt       when it arrived; played as late as the puppet is shown
--   actionSt       the sender's stamp of it (nil from an older mod)
--   actionPlaying  montage playing, until the puppet stops
--   stampedAt      when a state last came with a position (M.stamped)
--   ratio          GroundSpeed per cm/s, learned (see learnRatio)
function M.newState()
    return {
        want = nil, playing = nil, blend = { x = 0, y = 0 },
        action = nil, actionAt = 0, actionPlaying = nil, stampedAt = -100,
        ratio = 0.5, ratioLog = 0, lastRate = nil,
        -- The blend position last written (lastBlendSet: one was written) and
        -- when; the puppet's anim instance while the same asset plays (P3),
        -- and the per-frame tables kept with the state (P4).
        lastBlendSet = false, lastBlendX = 0, lastBlendY = 0, lastBlendAt = -100, ai = nil,
        pos = { x = 0, y = 0 }, moved = { fwd = 0, right = 0 },
        -- Character puppets (M.applyPawn): the anim instance kept and when it
        -- was asked for, the gait its override was built from, when the
        -- velocity was last written, whether as still, and the table for it.
        pawnAiObj = nil, pawnAiAt = -100, pawnWant = nil, velAt = -100, velStill = nil,
        velW = { X = 0, Y = 0, Z = 0 },
    }
end

-- Loaded assets are the same for every puppet.
local cache = {}
local lastLog = 0

-- Animations are played from the frame hook, and LoadAsset there flushes async
-- loading: "Loading is stuck, flush will never finish" took down the host and
-- the guest when the other player's dismantle montage was not loaded yet
-- (2026-12-01, since 0.2.26). The frame only finds what is loaded; the rest is
-- loaded by M.load from the mod loop.
local toLoad = {}   -- path -> cache key

local function find(cacheKey, path)
    local a = cache[cacheKey]
    if a and a:IsValid() then return a end
    a = StaticFindObject(path)
    if a and a:IsValid() then cache[cacheKey] = a return a end
    toLoad[path] = cacheKey
end

local function asset(key) return find(key, ASSETS[key]) end

-- The other players' montages (shots, tools) seen before, kept in state.json
-- ("puppetMontages"): loading one the first time it is played cost the host
-- 57 ms in one tick while a guest fired a rifle (2026-12-11). They are loaded
-- ahead, one per mod tick, from the start of the session.
local MONTAGES_KEPT = 48
local warm               -- paths still to load ahead (nil: not read yet)

local function remember(path)
    local okS, store = pcall(require, "store")
    if not okS then return end
    local list = store.get("puppetMontages") or {}
    for _, p in ipairs(list) do if p == path then return end end
    list[#list + 1] = path
    while #list > MONTAGES_KEPT do table.remove(list, 1) end
    store.set("puppetMontages", list)
end

function M.load()
    -- In the background (assets.lua): asked for now, taken when it is in.
    for path, cacheKey in pairs(toLoad) do
        local loaded = assets.want(path)
        if loaded then
            toLoad[path], cache[cacheKey] = nil, loaded
        elseif assets.failed(path) then
            toLoad[path] = nil
            log.error("puppet: could not load %s", path)
        end
    end
    if not warm then
        local okS, store = pcall(require, "store")
        warm = {}
        for _, p in ipairs((okS and store.get("puppetMontages")) or {}) do warm[#warm + 1] = p end
    end
    -- One ahead per tick, only when nothing was asked for now.
    local path = table.remove(warm)
    if path and not (cache[path] and cache[path]:IsValid()) then
        -- Asked for only: the frame finds it once it is in (find above).
        local a = assets.want(path)
        if a then cache[path] = a end
    end
end

-- The state that came with the position the puppet is placed at this frame.
-- While these arrive, the separate anim message (sent ahead of the shown
-- body) is only for an older mod on the other side.
function M.stamped(st, state)
    st.want, st.stampedAt = state, os.clock()
end

function M.handle(msg)
    if msg[1] ~= "amon" and msg[1] ~= "anim" then return false end
    local st = msg.from and M.stateOf(msg.from)
    if not st then return true end
    if msg[1] == "amon" then
        if msg[3] and msg[3]:find("^/Game/") then
            st.action, st.actionAt, st.actionSt = msg[3], os.clock(), tonumber(msg[4])
            if not find(st.action, st.action) then pcall(remember, st.action) end
            M.load()
        end
        return true
    end
    -- No game sends "anim" any more (the gait comes with pos); one from a
    -- development build still sets the gait while no pos has carried it.
    if os.clock() - st.stampedAt < 1 then return true end
    st.want = {
        fwd = tonumber(msg[3]) or 0, right = tonumber(msg[4]) or 0, up = tonumber(msg[5]) or 0,
        flags = msg[6] or "-", ladder = tonumber(msg[7]) or 0,
    }
    return true
end

local function hasFlag(want, flag) return want.flags:find(flag, 1, true) ~= nil end

-- Which asset, and the blend position or play rate for it. The blend position
-- goes into out (the state's own table: one per frame per puppet was garbage).
-- Sprint is one sequence, not a blend space: its play rate follows the puppet's
-- shown speed against the game's sprint speed, so the steps match the ground:
-- MaxWalkSpeed 510 x MaxWalkSprintSpeedMultiplier 1.35 cm/s (upstream bench 2026-12-06).
local SPRINT_SPEED = 690

local function choose(want, moved, seated, out, vel)
    if seated then return "seated" end
    if hasFlag(want, "L") then
        local down = want.ladder < 0
        return down and "ladderDown" or "ladderUp", nil, math.min(1.5, math.abs(want.ladder) / LADDER_RATE_REF)
    end
    if hasFlag(want, "D") then
        out.x, out.y = want.right, want.up
        return hasFlag(want, "S") and "diveFast" or "dive", out
    end
    if hasFlag(want, "W") then
        out.x, out.y = 0, math.sqrt(want.fwd ^ 2 + want.right ^ 2)
        return "swim", out
    end
    if hasFlag(want, "F") then return "fall" end
    if hasFlag(want, "B") and math.abs(want.fwd) < CRAFT_STILL and math.abs(want.right) < CRAFT_STILL then return "craft" end
    -- The blueprint lays weapon arms over the legs; one sequence at a time
    -- shows the aim standing still. Moving, the legs matter more: the weapon
    -- run sequence moved only the upper body (2026-11-18).
    if hasFlag(want, "G") and math.abs(want.fwd) < CRAFT_STILL and math.abs(want.right) < CRAFT_STILL then return "aim" end
    -- On the ground the legs follow how the puppet itself moves on screen, so
    -- the steps match the ground also while it eases or catches up.
    local x, y = want.right, want.fwd
    if moved then x, y = moved.right, moved.fwd end
    out.x, out.y = x, y
    if hasFlag(want, "C") then return "crouch", out end
    if hasFlag(want, "S") and want.fwd > 50 then
        local shown = vel and math.sqrt(vel.fwd ^ 2 + vel.right ^ 2)
        return "sprint", nil, shown and math.max(0.7, math.min(1.4, shown / SPRINT_SPEED)) or 1
    end
    return "move", out
end

-- Called every frame with the puppet's mesh. Returns false before the first
-- state has arrived (an older mod on the other side), so the caller keeps its
-- speed-based animation.
local function montage(path) return find(path, path) end

-- How far ahead of a stamped montage's moment the shown body may be before
-- the stamp counts as stale (another clock after a world load): played at once.
local STAMP_AHEAD_MAX = 1

-- Whether a waiting montage plays now. Stamped (and the puppet's shown moment
-- known, on the sender's clock): when the body shown reaches the moment the
-- sender started it, so the swing lines up with the movement whatever the
-- line met on its way (the 50 ms tick, Nagle, the relay). Else, as before,
-- delay after it arrived.
local function actionDue(st, delay, show)
    if st.actionSt and show then
        return show >= st.actionSt or st.actionSt > show + STAMP_AHEAD_MAX
            or os.clock() - st.actionAt > STAMP_AHEAD_MAX
    end
    return os.clock() - st.actionAt >= delay
end

-- The puppet plays a montage whole body, once, then goes back to locomotion.
local function applyAction(st, skc, delay, show)
    if st.action and not actionDue(st, delay, show) then return st.actionPlaying ~= nil end
    if st.action then
        local m = montage(st.action)
        if m then
            skc:PlayAnimation(m, false)
            pcall(function() skc:SetPlayRate(1) end)
            st.actionPlaying, st.playing, st.ai = st.action, nil, nil
            -- How far from the sender's moment it started (ms, + late), so the
            -- first sessions show whether the stamps line up.
            if log.debugOn then
                local off = (st.actionSt and show) and string.format(", %+.0f ms", (show - st.actionSt) * 1000) or ""
                log.debug("puppet: %s%s", st.action:match("([^/.]+)$"), off)
            end
        end
        st.action, st.actionSt = nil, nil
        return st.actionPlaying ~= nil
    end
    if not st.actionPlaying then return false end
    local ok, still = pcall(function() return skc:IsPlaying() end)
    if ok and still then return true end
    st.actionPlaying = nil
    return false
end

-- The blend spaces take the anim blueprint's GroundSpeed values, not cm/s.
-- Their ratio is learned from the stamped states against the puppet's own
-- movement at the same moment (start: half, as measured 2026-11-18).
local RATIO_MIN_SPEED = 100

local function learnRatio(st, moved)
    local want = st.want
    if not moved or os.clock() - st.stampedAt > 1 then return end
    if want.flags:find("[WDLF]") then return end
    local shown = math.sqrt(moved.fwd ^ 2 + moved.right ^ 2)
    local sent = math.sqrt(want.fwd ^ 2 + want.right ^ 2)
    if shown < RATIO_MIN_SPEED or sent < RATIO_MIN_SPEED * 0.25 then return end
    st.ratio = math.max(0.25, math.min(1, st.ratio * 0.98 + (sent / shown) * 0.02))
    if os.clock() - st.ratioLog >= 5 then
        st.ratioLog = os.clock()
        log.debug("puppet: legs %.0f/%.0f sent, %.0f/%.0f shown, ratio %.2f", want.fwd, want.right, moved.fwd * st.ratio, moved.right * st.ratio, st.ratio)
    end
end

-- The blend position is written at most this often (and only past the dead
-- band of 0.5): at 120 fps a walking puppet wrote it every frame (P3).
local BLEND_EVERY = 1 / 30

-- Every frame, for one puppet. st is that player's state (M.newState), vel
-- the puppet's own movement in its own frame (cm/s, fwd/right/up), delay how
-- far behind the other player it is shown, seated whether the player sits in
-- a vehicle (not the boat), show the moment of the other player's clock its
-- body is shown at (peers.lua's render time; nil while unknown).
function M.apply(st, skc, vel, delay, dt, seated, show)
    if applyAction(st, skc, delay or 0, show) then return true end
    local want = st.want
    if not want then return false end
    if vel then learnRatio(st, vel) end
    local moved
    if vel then
        moved = st.moved
        moved.fwd, moved.right = vel.fwd * st.ratio, vel.right * st.ratio
    end
    local key, pos, rate = choose(want, moved, seated, st.pos, vel)
    if key ~= st.playing then
        local a = asset(key)
        if not a then return false end
        skc:PlayAnimation(a, true)
        -- A new asset is a new anim instance on the puppet.
        st.playing, st.lastRate, st.lastBlendSet, st.ai = key, nil, false, nil
        if os.time() - lastLog >= 2 then
            lastLog = os.time()
            log.debug("puppet: %s (%s, front %.0f right %.0f)", key, want.flags, want.fwd, want.right)
        end
    end
    if pos and BLEND[key] then
        -- The puppet's movement is already smoothed; sent values are eased.
        local k = moved and (key == "move" or key == "crouch") and 1 or (1 - math.exp(-(dt or 0.05) / 0.15))
        local blend = st.blend
        blend.x = blend.x + (pos.x - blend.x) * k
        blend.y = blend.y + (pos.y - blend.y) * k
        local t = os.clock()
        if not st.lastBlendSet or ((math.abs(blend.x - st.lastBlendX) > 0.5 or math.abs(blend.y - st.lastBlendY) > 0.5)
            and t - st.lastBlendAt >= BLEND_EVERY) then
            local ai = st.ai
            if not ai then
                ai = skc:GetAnimInstance()
                if not (ai and ai:IsValid()) then ai = nil end
                st.ai = ai
            end
            if ai then ai:SetBlendSpacePosition({ X = blend.x, Y = blend.y, Z = 0 }) end
            st.lastBlendSet, st.lastBlendX, st.lastBlendY, st.lastBlendAt = true, blend.x, blend.y, t
        end
    end
    rate = math.floor((rate or 1) * 20 + 0.5) / 20
    if rate ~= st.lastRate then
        pcall(function() skc:SetPlayRate(rate) end)
        st.lastRate = rate
    end
    return true
end

-- A new puppet for this player (or a new world): nothing is playing on it.
function M.reset(st)
    if not st then return end
    st.playing, st.actionPlaying, st.action, st.lastRate, st.lastBlendSet = nil, nil, nil, nil, false
    st.actionSt, st.ai = nil, nil
end

-- The puppets as player characters (peers.lua PP, upstream 0.2.39): the game's
-- own anim blueprint runs on each. Its movement component does not tick and
-- only holds the velocity the legs read; the states the blueprint cannot see on
-- a character without input (sprint, crouch, swimming, ladder...) are written
-- over the blueprint's own right after its update (upstream bench 2026-12-06).
-- One override per puppet, by its anim instance's address: the hook runs for
-- every character's blueprint, this player's own included, which has none.
M.pawnMode = false

function M.mesh(puppet)
    if M.pawnMode then return puppet.Mesh end
    return puppet.SkeletalMeshComponent
end

local ABP_UPDATE = "/Game/Characters/Mannequins/Animations/ABP_Manny_New.ABP_Manny_New_C:BlueprintUpdateAnimation"
local overrides = {}        -- anim instance address -> { field = value }
local hooked
-- Kept for each puppet between frames (audit #50: with seven puppets every
-- frame asked each for its anim instance and axes and wrote its velocity,
-- standing still too): the anim instance for up to AI_KEEP s while valid;
-- the velocity at most every VEL_EVERY s, and while still (under VEL_STILL
-- cm/s: the smoothed speed never reaches 0) only once. A millisecond of slack:
-- two frames at 60 a second must make the 1/30 s.
local AI_KEEP, VEL_EVERY, VEL_STILL = 1, 1 / 30, 1
-- Called before and after every character's blueprint update: no closure per call.
local function writeFields(ctx)
    local x = ctx:get()
    local o = overrides[x:GetAddress()]
    if not o then return end
    for k, v in pairs(o) do x[k] = v end
end
local function writeOverride(ctx)
    if not next(overrides) then return end
    pcall(writeFields, ctx)
end

local function hookPawn()
    if hooked then return end
    hooked = true
    local ok, err = pcall(RegisterHook, ABP_UPDATE, writeOverride, writeOverride)
    if not ok then log.error("puppet: the hook on the anim blueprint failed: %s", tostring(err)) end
end

local SEAT_SLOT = "DefaultSlot"

-- Draw and holster montages carry the player's own raise/lower sound and the notifies that
-- move the tool to and from the hand. On the puppet the other player heard the sound as their
-- own (Zanek31 2026-12-07). The sequence inside has no notifies, so the puppet plays that in
-- the montage's slot instead. Path -> { seq, slot } or false; the same for every puppet.
local quiet = {}
local function quietPlay(m, path)
    local q = quiet[path]
    if q == nil then
        q = false
        pcall(function()
            local hand = false
            local arr = m.Notifies
            for i = 1, #arr do
                local o = arr[i].Notify
                local cls = o and o:IsValid() and o:GetClass():GetFName():ToString() or ""
                if cls:find("ToHand", 1, true) or cls:find("FromHand", 1, true) then hand = true end
            end
            local tr = hand and m.SlotAnimTracks[1]
            local seq = tr and tr.AnimTrack.AnimSegments[1].AnimReference
            if seq and seq:IsValid() then q = { seq = seq, slot = FName(tr.SlotName:ToString()) } end
        end)
        quiet[path] = q
    end
    return q
end

-- Every frame, for one puppet character. st is that player's state
-- (M.newState), vel its shown movement in its own frame (cm/s), delay how far
-- behind the other player it is shown, seated and show as for M.apply; skc
-- the character's body mesh (peers.lua p.skc, its Mesh).
function M.applyPawn(st, puppet, vel, delay, seated, show, skc)
    local t = realTime()
    local ai = st.pawnAiObj
    if not (ai and t - st.pawnAiAt < AI_KEEP and t >= st.pawnAiAt and ai:IsValid()) then
        ai = (skc or puppet.Mesh):GetAnimInstance()
        if not (ai and ai:IsValid()) then st.pawnAiObj = nil return end
        local addr = ai:GetAddress()
        if st.pawnAi ~= addr then
            if st.pawnAi then overrides[st.pawnAi] = nil end
            st.pawnWant = nil
        end
        st.pawnAiObj, st.pawnAiAt, st.pawnAi = ai, t, addr
    end
    hookPawn()
    local addr = st.pawnAi
    if st.action and actionDue(st, delay or 0, show) then
        local m = montage(st.action)
        if m then
            local q = quietPlay(m, st.action)
            if q and q.seq:IsValid() then
                ai:PlaySlotAnimationAsDynamicMontage(q.seq, q.slot, 0.2, 0.2, 1.0, 1, -1.0, 0.0)
            else
                ai:Montage_Play(m, 1.0, 0, 0.0, true)
            end
            if log.debugOn then log.debug("puppet: %s%s", st.action:match("([^/.]+)$"), q and " (without notifies)" or "") end
        end
        st.action, st.actionSt = nil, nil
    end
    -- In the world frame from the puppet's own axes: p.velWorld cannot stand
    -- in, on a boat it is in the deck's frame.
    local still = not vel or vel.fwd * vel.fwd + vel.right * vel.right + vel.up * vel.up < VEL_STILL * VEL_STILL
    if not (still and st.velStill) and (t - st.velAt >= VEL_EVERY - 0.001 or t < st.velAt) then
        st.velAt, st.velStill = t, still
        local w = st.velW
        if still then
            w.X, w.Y, w.Z = 0, 0, 0
        else
            local f, r = puppet:GetActorForwardVector(), puppet:GetActorRightVector()
            w.X, w.Y, w.Z = f.X * vel.fwd + r.X * vel.right, f.Y * vel.fwd + r.Y * vel.right, vel.up
        end
        local cm = puppet.CharacterMovement
        cm.Velocity = w
        cm.Acceleration = w
        puppet.RootComponent.ComponentVelocity = w
    end
    -- The override is built again only for a new gait (each pos line brings
    -- its own table), or when it is gone.
    local want = st.want
    if not want then
        overrides[addr], st.pawnWant = nil, nil
    elseif want ~= st.pawnWant or not overrides[addr] then
        st.pawnWant = want
        local o = overrides[addr] or {}
        overrides[addr] = o
        o.Sprinting, o.IsCrouching, o.IsFalling = hasFlag(want, "S"), hasFlag(want, "C"), hasFlag(want, "F")
        o.IsSwimming, o.IsDiving = hasFlag(want, "W"), hasFlag(want, "D")
        o.IsClimbingLadder, o.IsUsingLadder, o.ClimbLadderSpeed = hasFlag(want, "L"), hasFlag(want, "L"), want.ladder
        o.IsAlive, o.CraftWeight = not hasFlag(want, "X"), hasFlag(want, "B") and 1 or 0
    end
    if seated ~= (st.seatedPlaying or false) then
        st.seatedPlaying = seated
        if seated then
            local a = asset("seated")
            if a then pcall(function() ai:PlaySlotAnimationAsDynamicMontage(a, FName(SEAT_SLOT), 0.2, 0.2, 1.0, 100000, -1.0, 0.0) end)
            else st.seatedPlaying = false end
        else
            pcall(function() ai:StopSlotAnimation(0.2, FName(SEAT_SLOT)) end)
        end
    end
end

-- A new puppet character for this player, or the player gone.
function M.resetPawn(st)
    if not st then return end
    if st.pawnAi then overrides[st.pawnAi] = nil end
    st.pawnAi, st.seatedPlaying, st.action, st.actionSt = nil, false, nil, nil
    st.pawnAiObj, st.pawnAiAt, st.pawnWant, st.velAt, st.velStill = nil, -100, nil, -100, nil
end

return M
