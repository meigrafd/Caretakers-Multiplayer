-- The other player's locomotion on the puppet. The puppet cannot run the
-- player's anim blueprint (ABP_Manny_New froze without a pawn owner,
-- 2026-11-18), so the sender reads that blueprint's variables off its own
-- character and the puppet plays the same blend spaces and sequences the
-- blueprint uses, with the same inputs (speed in the character's frame / 2).
local M = {}
local net, log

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
    net, log = netModule, logFn
    realTime = realTimeFn or os.clock
end

-- Sending: at most 10 times a second, and only when something changed
-- (or once a second, so a lost message does not leave the puppet wrong).
local SEND_EVERY, KEEPALIVE, SPEED_STEP = 0.1, 1.0, 5
local lastSent, lastSentAt = nil, 0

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
    local okG, gear = pcall(require, "gear")
    if okG and gear.weaponInHand then f = f .. "G" end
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
function M.fields(pawn)
    local ai = pawn.Mesh:GetAnimInstance()
    if not (ai and ai:IsValid()) then return nil end
    return string.format("%.0f", ai.GroundSpeedForward or 0), string.format("%.0f", ai.GroundSpeedRight or 0),
        string.format("%.0f", ai.GroundSpeedUp or 0), flagsOf(ai), string.format("%.0f", ai.ClimbLadderSpeed or 0)
end

function M.send(pawn, now)
    local okM, ai0 = pcall(function() return pawn.Mesh:GetAnimInstance() end)
    if okM and ai0 and ai0:IsValid() then
        local ok, err = pcall(sendMontage, ai0)
        if not ok then log("montage-sändfel: %s", tostring(err)) end
    end
    if now - lastSentAt < SEND_EVERY then return end
    local ai = pawn.Mesh:GetAnimInstance()
    if not (ai and ai:IsValid()) then return end
    local s = {
        fwd = ai.GroundSpeedForward or 0, right = ai.GroundSpeedRight or 0, up = ai.GroundSpeedUp or 0,
        flags = flagsOf(ai), ladder = ai.ClimbLadderSpeed or 0,
    }
    local p = lastSent
    local changed = not p or p.flags ~= s.flags or math.abs(p.fwd - s.fwd) > SPEED_STEP
        or math.abs(p.right - s.right) > SPEED_STEP or math.abs(p.up - s.up) > SPEED_STEP
        or math.abs(p.ladder - s.ladder) > SPEED_STEP
    if not changed and now - lastSentAt < KEEPALIVE then return end
    lastSent, lastSentAt = s, now
    net.send("anim", string.format("%.0f", s.fwd), string.format("%.0f", s.right), string.format("%.0f", s.up), s.flags,
        string.format("%.0f", s.ladder))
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
        ratio = 0.5, ratioLog = 0, lastRate = nil, lastBlendSet = nil,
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

function M.load()
    for path, cacheKey in pairs(toLoad) do
        toLoad[path] = nil
        local ok, loaded = pcall(LoadAsset, path)
        if ok and loaded and loaded:IsValid() then cache[cacheKey] = loaded
        else log("docka: kunde inte ladda %s", path) end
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
            find(st.action, st.action)
            M.load()
        end
        return true
    end
    if os.clock() - st.stampedAt < 1 then return true end
    st.want = {
        fwd = tonumber(msg[3]) or 0, right = tonumber(msg[4]) or 0, up = tonumber(msg[5]) or 0,
        flags = msg[6] or "-", ladder = tonumber(msg[7]) or 0,
    }
    return true
end

-- Which asset, and the blend position or play rate for it.
local function choose(want, moved, seated)
    local function has(flag) return want.flags:find(flag, 1, true) ~= nil end
    if seated then return "seated" end
    if has("L") then
        local down = want.ladder < 0
        return down and "ladderDown" or "ladderUp", nil, math.min(1.5, math.abs(want.ladder) / LADDER_RATE_REF)
    end
    if has("D") then return has("S") and "diveFast" or "dive", { x = want.right, y = want.up } end
    if has("W") then return "swim", { x = 0, y = math.sqrt(want.fwd ^ 2 + want.right ^ 2) } end
    if has("F") then return "fall" end
    if has("B") and math.abs(want.fwd) < CRAFT_STILL and math.abs(want.right) < CRAFT_STILL then return "craft" end
    -- The blueprint lays weapon arms over the legs; one sequence at a time
    -- shows the aim standing still. Moving, the legs matter more: the weapon
    -- run sequence moved only the upper body (2026-11-18).
    if has("G") and math.abs(want.fwd) < CRAFT_STILL and math.abs(want.right) < CRAFT_STILL then return "aim" end
    -- On the ground the legs follow how the puppet itself moves on screen, so
    -- the steps match the ground also while it eases or catches up.
    local x, y = want.right, want.fwd
    if moved then x, y = moved.right, moved.fwd end
    if has("C") then return "crouch", { x = x, y = y } end
    if has("S") and want.fwd > 50 then return "sprint" end
    return "move", { x = x, y = y }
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
            st.actionPlaying, st.playing = st.action, nil
            -- How far from the sender's moment it started (ms, + late), so the
            -- first sessions show whether the stamps line up.
            local off = (st.actionSt and show) and string.format(", %+.0f ms", (show - st.actionSt) * 1000) or ""
            log("docka: %s%s", st.action:match("([^/.]+)$"), off)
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
        log("docka: ben %.0f/%.0f sänt, %.0f/%.0f visat, kvot %.2f", want.fwd, want.right, moved.fwd * st.ratio, moved.right * st.ratio, st.ratio)
    end
end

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
    local moved = vel and { fwd = vel.fwd * st.ratio, right = vel.right * st.ratio }
    local key, pos, rate = choose(want, moved, seated)
    if key ~= st.playing then
        local a = asset(key)
        if not a then return false end
        skc:PlayAnimation(a, true)
        st.playing, st.lastRate, st.lastBlendSet = key, nil, nil
        if os.time() - lastLog >= 2 then
            lastLog = os.time()
            log("docka: %s (%s, fram %.0f höger %.0f)", key, want.flags, want.fwd, want.right)
        end
    end
    if pos and BLEND[key] then
        -- The puppet's movement is already smoothed; sent values are eased.
        local k = moved and (key == "move" or key == "crouch") and 1 or (1 - math.exp(-(dt or 0.05) / 0.15))
        local blend = st.blend
        blend.x = blend.x + (pos.x - blend.x) * k
        blend.y = blend.y + (pos.y - blend.y) * k
        local last = st.lastBlendSet
        if not last or math.abs(blend.x - last.x) > 0.5 or math.abs(blend.y - last.y) > 0.5 then
            local ai = skc:GetAnimInstance()
            if ai and ai:IsValid() then ai:SetBlendSpacePosition({ X = blend.x, Y = blend.y, Z = 0 }) end
            st.lastBlendSet = { x = blend.x, y = blend.y }
        end
    end
    rate = rate or 1
    if rate ~= st.lastRate then
        pcall(function() skc:SetPlayRate(rate) end)
        st.lastRate = rate
    end
    return true
end

-- A new puppet for this player (or a new world): nothing is playing on it.
function M.reset(st)
    if not st then return end
    st.playing, st.actionPlaying, st.action, st.lastRate, st.lastBlendSet = nil, nil, nil, nil, nil
    st.actionSt = nil
end

return M
