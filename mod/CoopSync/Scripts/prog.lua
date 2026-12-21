-- Shared progression: level/exp, skills and enhancers live in the world save
-- (FGameProgress), so one world carries one progression for all players. While
-- they play, each game polls its own player state and sends a snapshot when it
-- changes; the receivers merge it upwards (progress never goes back).
--
-- With up to eight players: a snapshot goes to everyone (net.send) and is
-- merged the same way whoever sent it. Snapshots of several players that
-- arrive before the next tick are merged into one (the larger of each value),
-- none replaces another. Exp is the exception (audit #63): A, B and C
-- gaining 50, 30 and 20 at once all ended at A's +50, the largest. So a
-- guest's own gain since its last line goes with it (field 9) and the host
-- alone adds it up; the host's state, the sum, then reaches everyone as the
-- largest. Exp a game gives on another's word (a quest completed there,
-- M.mirrored) is no gain, or the host counted it twice. A game that is
-- ahead of a snapshot it receives says nothing by itself (its own state did
-- not change), so the host answers a player whose snapshot is behind with
-- its own, to that player only: a player who has just joined sends its
-- state once and gets what it lacks.
--
-- Skills and enhancers shared or separate (host setting "skills", hostset.lua;
-- user 2026-12-04: a skill one unlocked took the points of everyone, so no one
-- could specialise). Separate: level and exp are still shared (everyone has
-- the same points to spend), but skills, enhancers and the level-cap exp they
-- are bought with are each player's own. The points to spend come from the
-- level minus the cost of the skills held (the game keeps no counter), so a
-- player's skill set is all there is to keep. The host's are in its world
-- save; a guest gets the host's with the world and replaces them with its own,
-- kept in a file per host and world on the guest's computer like its
-- inventory (inv.lua), none the first time. The vault (what can be built and
-- crafted) is then each player's own too (user 2026-12-04: what one unlocked,
-- the other could build without spending a point): new vault items are not
-- sent nor taken, the guest keeps its vault items in the same file, and in
-- each game the items of skills it does not hold are taken out of the vault
-- once per world (what came from the host's save, or from the others while
-- the setting was shared). Items no skill gives (scanned) stay.
local M = {}
local log = require("log")
local json = require("json")
local store = require("store")

local LIB = "/Script/Voyage.Default__VoyageGameplayBlueprintFunctionLibrary"
local POLL_SECONDS = 2
local SOURCE_UNKNOWN = 9    -- EVoyageExperienceType::Unknown

local net, localPC, now, lobby, ioName
local lastPoll, lastSent = 0, nil
-- Separate mode, guest: the own skills put in place for this world (restored),
-- when the player state was first seen, and what the file holds now.
local restored, firstSeen, lastSaved = false, nil, nil
-- Separate mode: the vault cleaned of others' skill items in this world.
local pruned = false
M.RESTORE_DELAY = 5

-- Shared unless the host's setting says separate (also when there is no
-- session, or the host is a version without the setting).
function M.shared()
    local okH, v = pcall(function() return require("hostset").get("skills") end)
    return not (okH and v == false)
end
-- The snapshots received since the last tick, merged: { level, exp, cap,
-- skills = set of paths, enh = path -> points }.
local pending
-- Host: slot -> the last snapshot that player sent, until it has been
-- compared with the host's own state (apply).
local askers = {}
-- Exp (audit #63). base: the total exp here when the own gain was last
-- taken (nil until the world has settled: the save's exp comes in as a jump);
-- seenAt: when this world's player state was first polled. Host: ledger, the
-- total its own and the guests' gains add up to; aheadAt, since when its
-- state is above that (exp given on another's word that no gain matched,
-- taken as counted after MATCH seconds).
local XP = { MATCH = 10 }
local leaveHooked = false
local diagDone = false

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function playerState()
    local pc = localPC()
    local ps = pc and pc.PlayerState
    if ps and ps:IsValid() then return pc, ps end
end

-- Out-parameter arrays came back empty from these calls, so the assets are
-- listed with FindObjects and checked one by one.
-- The search walks every object, and with snapshots from seven players one
-- merge asks for both lists several times: a list is kept for a few seconds
-- (an asset that has gone in between is left out).
local ASSETS_KEEP = 10
local assetCache = {}       -- class name -> { at, list }
local function assets(className)
    local c = assetCache[className]
    if c and now and now() - c.at < ASSETS_KEEP then
        local list = {}
        for _, a in ipairs(c.list) do
            local okV, valid = pcall(function() return a:IsValid() end)
            if okV and valid then list[#list + 1] = a end
        end
        return list
    end
    local ok, found = pcall(FindObjects, 0, className, "", 0, 0, false)
    local list = {}
    for _, a in ipairs((ok and found) or {}) do
        local okV, valid = pcall(function() return a:IsValid() and not a:GetFullName():find("Default__", 1, true) end)
        if okV and valid then list[#list + 1] = a end
    end
    if now then assetCache[className] = { at = now(), list = list } end
    return list
end

local function skillsOf(ps)
    local list = {}
    for _, s in ipairs(assets("VoyageSkill")) do
        if ps:HasSkill(s) then list[#list + 1] = pathOf(s) end
    end
    table.sort(list)
    return list
end

-- The enhancer map is keyed by primary asset id; its name is the asset's name.
local function enhancersOf(ps)
    local byName = {}
    ps.PlayerGameProgress.Enhancers:ForEach(function(k, v)
        byName[k:get().PrimaryAssetName:ToString()] = v:get().Points
    end)
    local list = {}
    for _, e in ipairs(assets("VoyageEnhancer")) do
        local pts = byName[e:GetFName():ToString()]
        if pts and pts > 0 then list[#list + 1] = pathOf(e) .. "=" .. pts end
    end
    table.sort(list)
    return list
end

local function expOf(ps)
    local d = ps:GetPlayerProgressPersistentData()
    return d.Level, d.exp, d.LevelCapExp
end

-- Experience as one number, so two snapshots can be compared and the gap given.
local function totalExp(level, exp)
    local lib = StaticFindObject(LIB)
    return lib:GetTotalExpRequired(1, level) + exp
end

local function snapshot(ps)
    local level, exp, cap = expOf(ps)
    local okS, skills = pcall(skillsOf, ps)
    local okE, enh = pcall(enhancersOf, ps)
    if log.debugOn and not diagDone then
        diagDone = true
        log.debug("progression: level %d, exp %d, cap exp %d, skills %s of %d, enhancers %s of %d", level, exp, cap,
            okS and #skills or tostring(skills), #assets("VoyageSkill"), okE and #enh or tostring(enh),
            #assets("VoyageEnhancer"))
    end
    return {
        level = level, exp = exp, cap = cap,
        skills = okS and skills or nil, enh = okE and enh or nil,
    }
end

-- The host's world this game is in (lobby.worldGen, 0 without one): a snapshot
-- carries it, and one from another world is dropped (audit #37).
local function worldGen()
    local ok, g = pcall(function() return lobby and lobby.worldGen and lobby.worldGen() end)
    return tostring((ok and tonumber(g)) or 0)
end

local function encode(s)
    return s.level, s.exp, s.cap, table.concat(s.skills or {}, ","), table.concat(s.enh or {}, ","), worldGen()
end

-- The exp gained here by this player since the last call: 0 until the world
-- has settled, and always 0 for the host's line (it counts its own itself).
local function ownGain(ps)
    local level, exp = expOf(ps)
    local c = totalExp(level, exp)
    XP.seenAt = XP.seenAt or now()
    if now() - XP.seenAt < M.RESTORE_DELAY or not XP.base then
        XP.base, XP.ledger = c, c
        return 0
    end
    local g = c - XP.base
    XP.base = c
    if g <= 0 then return 0 end
    if net.isHost() then
        XP.ledger = XP.ledger + g
        return 0
    end
    return g
end

-- A snapshot out, with the own gain as field 9; to one player or to all.
local function sendSnap(snap, gain, slot)
    local f = { encode(snap) }
    f[#f + 1] = gain or 0
    if slot then net.sendTo(slot, "prog", table.unpack(f)) else net.send("prog", table.unpack(f)) end
end

-- A total exp as a level/exp pair, from a level at or below it.
local function pairOf(total, level)
    local lib = StaticFindObject(LIB)
    local at = lib:GetTotalExpRequired(1, level)
    for _ = 1, 100 do
        local nxt = lib:GetTotalExpRequired(1, level + 1)
        if nxt > total or nxt <= at then break end
        level, at = level + 1, nxt
    end
    return level, total - at
end

-- Host: the level/exp pair to take, the largest of its own state, the
-- ledger with the guests' gains added and what the others' lines said; and
-- whether the gains raised it (then it is news for everyone).
local function hostTarget(ps, p)
    local level, exp = expOf(ps)
    local c = totalExp(level, exp)
    if not XP.base then return p.level, p.exp, false end
    XP.ledger = XP.ledger + (p.gain or 0)
    local t = math.max(c, XP.ledger, totalExp(p.level, p.exp))
    if t <= c then return level, exp, false end
    if t == totalExp(p.level, p.exp) then return p.level, p.exp, (p.gain or 0) > 0 end
    local l2, e2 = pairOf(t, level)
    return l2, e2, (p.gain or 0) > 0
end

-- Host: exp above the ledger that no guest's gain matched in MATCH seconds
-- (given on another's word in this game only) is taken as counted.
local function settleLedger(ps)
    if not (XP.base and net.isHost()) then return end
    local c = totalExp(expOf(ps))
    if c <= XP.ledger then XP.aheadAt = nil return end
    XP.aheadAt = XP.aheadAt or now()
    if now() - XP.aheadAt >= XP.MATCH then XP.ledger, XP.aheadAt = c, nil end
end

local function setOf(str)
    local set = {}
    for item in (str or ""):gmatch("[^,]+") do set[item] = true end
    return set
end

local function applyExp(ps, level, exp, cap, withCap)
    local myLevel, myExp, myCap = expOf(ps)
    local gap = totalExp(level, exp) - totalExp(myLevel, myExp)
    if gap > 0 then
        -- Exp from the others is not this player's gain, whatever GainExp made of it.
        local before = totalExp(myLevel, myExp)
        local function rebase() if XP.base then XP.base = XP.base + totalExp(expOf(ps)) - before end end
        local ok, res = pcall(function() return ps:GainExp({ Source = SOURCE_UNKNOWN, Amount = gap }) end)
        local l2, e2 = expOf(ps)
        -- A level reached is worth reading in every log; the exp alone is detail.
        local say = (l2 ~= myLevel) and log.warn or log.debug
        say("progression: exp +%d (GainExp %s) -> level %d exp %d, should be level %d exp %d",
            gap, ok and tostring(res) or tostring(res), l2, e2, level, exp)
        -- GainExp may scale the amount; the stored values are set to match.
        if l2 ~= level or e2 ~= exp then
            local okW, errW = pcall(function()
                local pd = ps.PlayerGameProgress.PlayerData
                pd.Level = level
                pd.exp = exp
            end)
            local l3, e3 = expOf(ps)
            local say = okW and log.debug or log.error
            say("progression: wrote level/exp directly (%s) -> level %d exp %d", okW and "ok" or tostring(errW), l3, e3)
        end
        rebase()
    end
    if not withCap then return end
    local _, _, cap2 = expOf(ps)
    if cap > cap2 then
        local ok, err = pcall(function() ps.PlayerGameProgress.PlayerData.LevelCapExp = cap end)
        local say = ok and log.debug or log.error
        say("progression: cap exp %d -> %d (%s)", cap2, cap, ok and "ok" or tostring(err))
    end
end

local function applySkills(ps, remote)
    local mine = setOf(table.concat(skillsOf(ps), ","))
    for path in pairs(remote) do
        if not mine[path] then
            local skill = StaticFindObject(path)
            if skill and skill:IsValid() then
                local ok, res = pcall(function() return ps:AddSkill(skill, true) end)
                local say = (ok and res) and log.debug or log.error
                say("progression: skill %s -> %s", path, ok and tostring(res) or tostring(res))
            else
                log.warn("progression: cannot find skill %s", path)
            end
        end
    end
end

-- "path=points,..." or a list of "path=points" as path -> points.
local function pointsOf(items)
    local map = {}
    if type(items) == "string" then
        for item in items:gmatch("[^,]+") do
            local path, pts = item:match("^(.*)=(%d+)$")
            if path then map[path] = tonumber(pts) end
        end
    else
        for _, item in ipairs(items or {}) do
            local path, pts = item:match("^(.*)=(%d+)$")
            if path then map[path] = tonumber(pts) end
        end
    end
    return map
end

local function applyEnhancers(ps, remote)
    local mine = pointsOf(enhancersOf(ps))
    for path, pts in pairs(remote) do
        local have = mine[path] or 0
        if pts and pts > have then
            local enh = StaticFindObject(path)
            if enh and enh:IsValid() then
                local ok, res = pcall(function() return ps:AddEnhancer(enh, pts - have) end)
                local after = 0
                for _, e in ipairs(enhancersOf(ps)) do
                    local p2, n2 = e:match("^(.*)=(%d+)$")
                    if p2 == path then after = tonumber(n2) end
                end
                local say = ok and log.debug or log.error
                say("progression: enhancer %s %d -> %d (AddEnhancer +%d %s)", path, have, after, pts - have,
                    ok and tostring(res) or tostring(res))
            else
                log.warn("progression: cannot find enhancer %s", path)
            end
        end
    end
end

-- Is the higher level/exp pair the first one?
local function expAhead(level, exp, level2, exp2)
    return level > level2 or (level == level2 and exp > exp2)
end

-- A received snapshot into the ones waiting: the larger of each value, so the
-- order they came in and who sent them make no difference.
local function mergePending(s)
    local p = pending
    if not p then
        pending = s
        return
    end
    if expAhead(s.level, s.exp, p.level, p.exp) then p.level, p.exp = s.level, s.exp end
    p.gain = (p.gain or 0) + (s.gain or 0)
    if s.cap > p.cap then p.cap = s.cap end
    for path in pairs(s.skills) do p.skills[path] = true end
    for path, pts in pairs(s.enh) do
        if pts > (p.enh[path] or 0) then p.enh[path] = pts end
    end
end

-- Does a player's snapshot lack something this game's state has?
local function behind(theirs, mine, shared)
    if expAhead(mine.level, mine.exp, theirs.level, theirs.exp) then return true end
    if not shared then return false end
    if mine.cap > theirs.cap then return true end
    for _, path in ipairs(mine.skills or {}) do
        if not theirs.skills[path] then return true end
    end
    for path, pts in pairs(pointsOf(mine.enh)) do
        if pts > (theirs.enh[path] or 0) then return true end
    end
    return false
end

local function apply()
    local _, ps = playerState()
    if not (ps and pending) then return end
    local p = pending
    pending = nil
    -- A change made here since the last poll (a skill just unlocked) goes out
    -- first: below, the merged state is marked as sent, and the change with it.
    local pre = snapshot(ps)
    if table.concat({ encode(pre) }, "|") ~= lastSent then sendSnap(pre, ownGain(ps)) end
    local shared = M.shared()
    local summed = false
    if net.isHost() then
        local okT, l, e, s = pcall(hostTarget, ps, p)
        if okT then p.level, p.exp, summed = l, e, s else log.error("progression exp error: %s", tostring(l)) end
    end
    local ok, err = pcall(applyExp, ps, p.level, p.exp, p.cap, shared)
    if not ok then log.error("progression exp error: %s", tostring(err)) end
    if shared then
        ok, err = pcall(applySkills, ps, p.skills)
        if not ok then log.error("progression skill error: %s", tostring(err)) end
        ok, err = pcall(applyEnhancers, ps, p.enh)
        if not ok then log.error("progression enhancer error: %s", tostring(err)) end
    end
    -- Whatever changed here came from the others and is not news for them.
    local mine = snapshot(ps)
    lastSent = table.concat({ encode(mine) }, "|")
    -- Host: the guests' gains added up are news for everyone, and the line to
    -- all is the answer for a player behind too (not sent twice).
    if summed then
        sendSnap(mine, 0)
        askers = {}
        return
    end
    -- Host: a player whose snapshot lacks something gets the host's state, and
    -- only that player (the others are in step, or get their own answer).
    -- Guests never answer: seven answers to one snapshot would be six too many.
    if net.isHost() then
        for slot, theirs in pairs(askers) do
            local okB, isBehind = pcall(behind, theirs, mine, shared)
            if okB and isBehind then
                sendSnap(mine, 0, slot)
                log.debug("progression: player %d is behind, host's state sent there", slot)
            end
        end
    end
    askers = {}
end

function M.init(netModule, logFn, localPCFn, nowFn, lobbyModule, io)
    net, log, localPC, now = netModule, log.of(logFn), localPCFn, nowFn
    lobby, ioName = lobbyModule, io
    if io then store.init(io, logFn) end
    if not leaveHooked and M.peers then
        leaveHooked = true
        -- The slot may be the next player's: no answer meant for the one who left.
        M.peers.onLeave(function(slot) askers[slot] = nil end)
    end
end

-- Skills given again are not unlocked again. AddSkill treats each as new
-- whatever its flag says (the flag is only the sound; read in the game's
-- program 2026-12-15): it begins the skill's QuestOnUnlock even if that was
-- finished, shows the unlock note for every tool or weapon of the skill, and
-- one for the items the vault lacked. So a guest got the notes and the quest
-- "build from scan" at every join, and so did the host while checkVault had to
-- fill its vault at every load (reports 20261212 to 20261215: the quest
-- restarts in the same seconds as the skills). While fn runs the notes go to a
-- list that does not exist: the game looks the number up (0 to 3), finds none
-- and shows nothing.
local NOTE_LISTS = { "SkillToolUnlockMessageListIndex", "SkillVaultUnlockMessageListIndex",
    "PaintSetVaultUnlockMessageListIndex", "ScanVaultUnlockMessageListIndex", "DiscoveryMessageListIndex" }
local function quietly(ps, fn)
    local was = {}
    for _, f in ipairs(NOTE_LISTS) do
        pcall(function()
            local v = ps[f]
            if math.type(v) ~= "integer" then return end
            ps[f] = -1
            was[f] = v
        end)
    end
    local ok, err = pcall(fn)
    for f, v in pairs(was) do pcall(function() ps[f] = v end) end
    if not ok then error(err, 0) end
end

-- AddSkill without the skill's quest (inside quietly). The quest is put back
-- into the skill at once: learned in play, it begins as always.
local function giveBack(ps, skill)
    local unlock, quest
    pcall(function()
        local u = skill.Unlock
        local q = u and u.QuestOnUnlock
        if q and q:IsValid() then
            u.QuestOnUnlock = nil
            unlock, quest = u, q
        end
    end)
    local ok, added = pcall(function() return ps:AddSkill(skill, false) end)
    if quest then
        local okQ, errQ = pcall(function() unlock.QuestOnUnlock = quest end)
        if not okQ then log.error("progression: the quest of a skill could not be put back: %s", tostring(errQ)) end
    end
    if not ok then error(added, 0) end
    return added
end

-- The vault (the build menu) holds what the skills unlocked. A world saved
-- after a death comes back without the player and an empty vault while the
-- skills remain, so nothing could be built (2026-11-15). Once per loaded
-- world: if a held skill's item is missing from the vault, the skills are
-- added again and the game refills the vault as on unlocking.
local PLAYER_VAULT = 2
local vaultCheckedFor
local function checkVault(pc, ps)
    local vault = pc:GetInventoryComponent(PLAYER_VAULT)
    if not (vault and vault:IsValid()) then return end
    local held, missing = {}, nil
    for _, s in ipairs(assets("VoyageSkill")) do
        if ps:HasSkill(s) then
            held[#held + 1] = pathOf(s)
            pcall(function()
                s.Items:ForEach(function(_, e)
                    local it = e:get()
                    if it and it:IsValid() and vault:GetNumItems(it) == 0 then missing = missing or it:GetFName():ToString() end
                end)
            end)
        end
    end
    if not missing then return end
    ps.PlayerGameProgress.Skills:Empty()
    local n = 0
    quietly(ps, function()
        for _, path in ipairs(held) do
            local s = StaticFindObject(path)
            if s and s:IsValid() and giveBack(ps, s) then n = n + 1 end
        end
    end)
    log("progression: vault lacked %s, %d of %d skills added again", missing, n, #held)
    -- The save held no player character (inv.lua puts its things back).
    M.playerMissing = true
end

-- Scanning puts the item in the scanner's vault only (2026-11-15). New vault
-- items are sent and added to the other's vault; nothing is ever taken out.
-- Skills separate: what no skill gives (a scanned item) is still everyone's.
-- A scan costs no points, and a mission that asks to scan parts waited for
-- each player to scan them again (user 2026-12-18: a guest scanned the
-- electro triode, the others had it neither in the build menu nor done).
-- Only items of skills stay each player's own. This is the build menu only:
-- that the item counts as scanned for the others' missions is scans.lua.
local vaultKnown, vaultPrint = nil, nil
local skillItems    -- defined below, by pruneVault
-- Item path -> true for every item some skill gives; read once per world
-- (the skills are assets, they do not change in a session).
local bySkill
function M.fromSkill(path)
    if not bySkill then
        local all = skillItems(nil)
        if next(all) then bySkill = all else return true end
    end
    return bySkill[path] == true
end

local function vaultItems(vault)
    local set = {}
    for _, e in ipairs(vault:GetAllItems() or {}) do
        local okG, it = pcall(function() return e:get() end)
        it = (okG and it) or e
        if it:IsValid() then set[pathOf(it)] = true end
    end
    return set
end

local function pollVault(pc)
    local vault = pc:GetInventoryComponent(PLAYER_VAULT)
    if not (vault and vault:IsValid()) then return end
    local fp = vault:GetTotalNumItems() .. ":" .. vault:GetNumOccupiedSlots()
    if fp == vaultPrint then return end
    vaultPrint = fp
    local set = vaultItems(vault)
    if vaultKnown then
        local shared, new = M.shared(), {}
        for path in pairs(set) do
            if not vaultKnown[path] and (shared or not M.fromSkill(path)) then new[#new + 1] = path end
        end
        if #new > 0 then
            table.sort(new)
            net.send("vault", table.concat(new, ";"))
            if log.debugOn then log.debug("progression: new in the vault, sent: %s", table.concat(new, ", ")) end
        end
    end
    vaultKnown = set
end

local function addToVault(list)
    local shared = M.shared()
    local pc = localPC()
    local vault = pc and pc:GetInventoryComponent(PLAYER_VAULT)
    if not (vault and vault:IsValid()) then return end
    for path in (list or ""):gmatch("[^;]+") do
        -- Separate: what another got by a skill is theirs (a sender of an
        -- older version sent those too); a scanned item is everyone's.
        if not shared and M.fromSkill(path) then goto next end
        local item = StaticFindObject(path)
        if not (item and item:IsValid()) then
            pcall(LoadAsset, path:match("^(.-)%.") or path)
            item = StaticFindObject(path)
        end
        if item and item:IsValid() and vault:GetNumItems(item) == 0 then
            local added = vault:AddItems({ [item] = 1 }, false, true, 0)
            log.debug("progression: %s into the vault from another player: %s", path:match("[^%.]+$") or path, tostring(added))
        end
        if vaultKnown then vaultKnown[path] = true end
        ::next::
    end
end

-- Separate mode, guest: the key under which its own skills, enhancers and
-- level-cap exp for this host and world are kept (nil when not a guest of a
-- known host world).
local function ownKey()
    local key = lobby and lobby.role and lobby.role() == "guest" and lobby.guestKey and lobby.guestKey()
    return key and ioName and key or nil
end

-- What is kept: "cap=N", "skill=path", "enh=path=points", "vault=path", sorted.
local function ownText(s, vault)
    local lines = { "cap=" .. tostring(s.cap or 0) }
    for _, path in ipairs(s.skills or {}) do lines[#lines + 1] = "skill=" .. path end
    for _, item in ipairs(s.enh or {}) do lines[#lines + 1] = "enh=" .. item end
    local v = {}
    for path in pairs(vault or {}) do v[#v + 1] = path end
    table.sort(v)
    for _, path in ipairs(v) do lines[#lines + 1] = "vault=" .. path end
    return table.concat(lines, "\n") .. "\n"
end

-- What a new world's vault holds for every new player (the start skills'
-- items, read off a new world 2026-12-10). In separate mode a guest started
-- with no skill at all, and pruneVault took these out: no dismantle tool,
-- head light, repair tool, crowbar or cables to build (players' report
-- 2026-12-10). The start skills stay, and these items never go.
M.START_ITEMS = {
    ["/Game/Data/Assets/Equipment/Hands/DA_Equipment_DismantleTool.DA_Equipment_DismantleTool"] = true,
    ["/Game/Data/Assets/Equipment/Hands/DA_Equipment_RepairTool.DA_Equipment_RepairTool"] = true,
    ["/Game/Data/Assets/Equipment/Head/DA_Equipment_HeadLight.DA_Equipment_HeadLight"] = true,
    ["/Game/Data/Assets/Equipment/Melee/DA_Equipment_Melee_Crowbar.DA_Equipment_Melee_Crowbar"] = true,
    ["/Game/Data/Assets/Cable/DA_Cable_Electricity.DA_Cable_Electricity"] = true,
    ["/Game/Data/Assets/Cable/DA_Cable_Extender_Electricity.DA_Cable_Extender_Electricity"] = true,
    ["/Game/Data/Assets/Parts/DA_Part_OpticalLens.DA_Part_OpticalLens"] = true,
    ["/Game/Data/Assets/Parts/DA_Part_BatteryCell.DA_Part_BatteryCell"] = true,
}

-- A start skill: it gives items, all of them start items.
local function startSkill(s)
    local any, other = false, false
    pcall(function()
        s.Items:ForEach(function(_, e)
            local it = e:get()
            if it and it:IsValid() then
                any = true
                if not M.START_ITEMS[pathOf(it)] then other = true end
            end
        end)
    end)
    return any and not other
end

-- Item path -> true for every item some skill puts in the vault, and the
-- items of the skills this player holds.
function skillItems(ps)
    local all, mine = {}, {}
    for _, s in ipairs(assets("VoyageSkill")) do
        local held = ps and ps:HasSkill(s)
        pcall(function()
            s.Items:ForEach(function(_, e)
                local it = e:get()
                if it and it:IsValid() then
                    local p = pathOf(it)
                    all[p] = true
                    if held then mine[p] = true end
                end
            end)
        end)
    end
    return all, mine
end

-- Separate mode: out of the vault what only skills this player lacks give.
local function pruneVault(pc, ps)
    local vault = pc:GetInventoryComponent(PLAYER_VAULT)
    if not (vault and vault:IsValid()) then return end
    local all, mine = skillItems(ps)
    local out = {}
    for path in pairs(vaultItems(vault)) do
        if all[path] and not mine[path] and not M.START_ITEMS[path] then
            local item = StaticFindObject(path)
            if item and item:IsValid() then
                local n = vault:GetNumItems(item)
                if n > 0 then vault:RemoveItem(item, n, -1, false) out[#out + 1] = path:match("[^%.]+$") or path end
            end
        end
    end
    vaultPrint = nil
    if #out > 0 then
        table.sort(out)
        log("progression: %d out of the vault (skills I do not hold): %s", #out, table.concat(out, ", "))
    end
end

-- The kept values from ownText's lines.
local function parseOwn(text)
    local own = { cap = 0, skills = {}, enh = {}, vault = {} }
    for line in text:gmatch("[^\r\n]+") do
        local k, v = line:match("^(%a+)=(.+)$")
        if k == "cap" then own.cap = tonumber(v) or 0
        elseif k == "skill" then own.skills[#own.skills + 1] = v
        elseif k == "enh" and v:match("^.*=%d+$") then own.enh[#own.enh + 1] = v
        elseif k == "vault" then own.vault[#own.vault + 1] = v end
    end
    return own
end

-- In state.json ("guestProgression", store.lua), per host world:
-- { levelCapExp, skills = [path], enhancers = [{ item, points }], vault = [path] }.
local function toEntry(own)
    local enh = json.array()
    for _, s in ipairs(own.enh) do
        local item, points = s:match("^(.*)=(%d+)$")
        if item then enh[#enh + 1] = { item = item, points = tonumber(points) } end
    end
    local skills, vault = json.array(), json.array()
    for i, p in ipairs(own.skills) do skills[i] = p end
    for i, p in ipairs(own.vault) do vault[i] = p end
    return { levelCapExp = own.cap, skills = skills, enhancers = enh, vault = vault }
end

local function strings(t)
    local out = {}
    for _, v in ipairs(type(t) == "table" and t or {}) do
        if type(v) == "string" then out[#out + 1] = v end
    end
    return out
end

local function fromEntry(e)
    local own = { cap = 0, skills = {}, enh = {}, vault = {} }
    if type(e) ~= "table" then return own, false end
    own.cap = type(e.levelCapExp) == "number" and e.levelCapExp or 0
    own.skills, own.vault = strings(e.skills), strings(e.vault)
    for _, x in ipairs(type(e.enhancers) == "table" and e.enhancers or {}) do
        if type(x) == "table" and type(x.item) == "string" and math.type(x.points) == "integer" then
            own.enh[#own.enh + 1] = x.item .. "=" .. x.points
        end
    end
    return own, true
end

local function readOwn(key)
    -- Until 0.3.27 a file per host world.
    store.migrate("progression_" .. key .. ".txt", function(s)
        store.setIn("guestProgression", key, toEntry(parseOwn(s)))
    end)
    return fromEntry(store.getIn("guestProgression", key))
end

local function writeOwn(key, text)
    return store.setIn("guestProgression", key, toEntry(parseOwn(text)))
end

-- The world came with the host's skills: they make way for the guest's own.
-- The points follow by themselves.
local function restoreOwn(pc, ps, path)
    local own, found = readOwn(path)
    local gp = ps.PlayerGameProgress
    local start = {}
    for _, s in ipairs(assets("VoyageSkill")) do
        if ps:HasSkill(s) and startSkill(s) then start[#start + 1] = s end
    end
    -- The vault items it had (scanned ones too) before the skills: AddSkill
    -- then finds them there and unlocks nothing. Without the vault's change
    -- call (bNotifyChanged): they are not new to this player. The others'
    -- skill items go out in pruneVault right after.
    local vault = pc:GetInventoryComponent(PLAYER_VAULT)
    local put = 0
    if vault and vault:IsValid() then
        for _, p in ipairs(own.vault) do
            local item = StaticFindObject(p)
            if not (item and item:IsValid()) then
                pcall(LoadAsset, p:match("^(.-)%.") or p)
                item = StaticFindObject(p)
            end
            if item and item:IsValid() and vault:GetNumItems(item) == 0 then
                vault:AddItems({ [item] = 1 }, false, false, 0)
                put = put + 1
            end
        end
    end
    gp.Skills:Empty()
    local n = 0
    quietly(ps, function()
        for _, p in ipairs(own.skills) do
            local s = StaticFindObject(p)
            if s and s:IsValid() and giveBack(ps, s) then n = n + 1 end
        end
        for _, s in ipairs(start) do
            if not ps:HasSkill(s) and giveBack(ps, s) then n = n + 1 end
        end
    end)
    pcall(function() gp.Enhancers:Empty() end)
    local m = 0
    for p, pts in pairs(pointsOf(own.enh)) do
        local e = StaticFindObject(p)
        if e and e:IsValid() and pts > 0 then pcall(function() ps:AddEnhancer(e, pts) end) m = m + 1 end
    end
    pcall(function() gp.PlayerData.LevelCapExp = own.cap end)
    log("progression: own skills for this world (%s): %d skills, %d enhancers, level-cap exp %d, %d items into the vault",
        found and "saved" or "none yet", n, m, own.cap, put)
end

-- The player's skills are the ones this world is played with: always, but
-- for a guest with skills of its own, whose kept ones come in a few seconds
-- after the world (restoreOwn replaces what the host's save held).
function M.settled()
    local _, ps = playerState()
    if not ps then return false end
    if M.shared() or not ownKey() then return true end
    return restored
end

-- Skills the finished steps of a mission give (questskills.lua), whatever the
-- host's setting says: a mission is everyone's, and so is what it gives
-- (they cost no point and cannot be bought). quiet: what the world came
-- with, given without the game's notes and without the skill's own quest,
-- as the skills of a loaded world are; else as the game gives a skill in
-- play. Returns how many were given, nil without a player.
function M.giveMission(quest, paths, quiet)
    local _, ps = playerState()
    if not ps then return nil end
    local given = {}
    for _, path in ipairs(paths) do
        local skill = StaticFindObject(path)
        if not (skill and skill:IsValid()) then
            pcall(LoadAsset, path:match("^(.-)%.") or path)
            skill = StaticFindObject(path)
        end
        if not (skill and skill:IsValid()) then
            log.warn("progression: cannot find skill %s of the mission %s", path, quest)
        elseif not ps:HasSkill(skill) then
            local ok, res
            if quiet then
                ok, res = pcall(function()
                    local added
                    quietly(ps, function() added = giveBack(ps, skill) end)
                    return added
                end)
            else
                ok, res = pcall(function() return ps:AddSkill(skill, true) end)
            end
            if ok and res then
                given[#given + 1] = path:match("[^%.]+$") or path
            else
                log.error("progression: skill %s of the mission %s not given: %s", path, quest, tostring(res))
            end
        end
    end
    if #given > 0 then
        log("progression: %d skills of the mission %s given here (%s): %s", #given, quest,
            quiet and "its steps were done when the world came" or "a step was done", table.concat(given, ", "))
    end
    return #given
end

-- Separate mode, guest: own skills in place once per world, then kept in the
-- file whenever they change.
local function ownTick(pc, ps)
    if M.shared() then return end
    local path = ownKey()
    if path and not restored then
        firstSeen = firstSeen or now()
        if now() - firstSeen < M.RESTORE_DELAY then return end
        restored = true
        local ok, err = pcall(restoreOwn, pc, ps, path)
        if not ok then log.error("progression: own skills could not be put in place: %s", tostring(err)) end
        assetCache = {}
        -- What the missions gave while this player was away is not among them.
        pcall(function() require("questskills").again() end)
    end
    -- The host (no own file: its world save keeps its vault) and a guest
    -- after its restore: the others' skill items out, once per world.
    if not pruned and (path or (lobby and lobby.role and lobby.role() == "host")) then
        pruned = true
        local ok, err = pcall(pruneVault, pc, ps)
        if not ok then log.error("progression valve error: %s", tostring(err)) end
    end
    if not path then return end
    local vault = pc:GetInventoryComponent(PLAYER_VAULT)
    local items = vault and vault:IsValid() and vaultItems(vault) or {}
    local text = ownText(snapshot(ps), items)
    if text ~= lastSaved and writeOwn(path, text) then lastSaved = text end
end

function M.tick()
    if pending then apply() end
    local pcNow, psNow = playerState()
    if pcNow and pcNow:GetAddress() ~= vaultCheckedFor then
        vaultCheckedFor = pcNow:GetAddress()
        -- A new world: its vault is the starting point, nothing to send.
        vaultKnown, vaultPrint = nil, nil
        local okV, errV = pcall(checkVault, pcNow, psNow)
        if not okV then log.error("progression valve error: %s", tostring(errV)) end
    end
    if now() - lastPoll < POLL_SECONDS then return end
    lastPoll = now()
    local pcV, ps = playerState()
    if not ps then return end
    local okP, errP = pcall(pollVault, pcV)
    if not okP then log.error("progression valve error: %s", tostring(errP)) end
    local okO, errO = pcall(ownTick, pcV, ps)
    if not okO then log.error("progression: own skills: %s", tostring(errO)) end
    XP.seenAt = XP.seenAt or now()
    local snap = snapshot(ps)
    local enc = table.concat({ encode(snap) }, "|")
    if enc ~= lastSent then
        lastSent = enc
        sendSnap(snap, ownGain(ps))
    end
    local okL, errL = pcall(settleLedger, ps)
    if not okL then log.error("progression exp error: %s", tostring(errL)) end
end

-- fn gives exp on another player's word (a quest or task completed here
-- because it was there, a repair mirrored): that exp is not this player's
-- gain, the one who did it counts it (quests.lua, repair.lua).
function M.mirrored(fn)
    local okP, _, ps = pcall(playerState)
    local okB, before = pcall(function() return okP and totalExp(expOf(ps)) end)
    local res = table.pack(pcall(fn))
    local okA, after = pcall(function() return totalExp(expOf(ps)) end)
    if okB and okA and before and XP.base then XP.base = XP.base + after - before end
    if not res[1] then error(res[2], 0) end
    return table.unpack(res, 2, res.n)
end

function M.handle(msg)
    if msg[1] == "vault" then
        local ok, err = pcall(addToVault, msg[3])
        if not ok then log.error("progression valve error: %s", tostring(err)) end
        return true
    end
    if msg[1] ~= "prog" then return false end
    -- Taken in another world: a guest still in the one the host left, a line
    -- from the host's backlog, or relayed into a waiting guest's buffer.
    if tostring(tonumber(msg[8])) ~= worldGen() then
        log.debug("progression: state from another world (%s, here %s), dropped", tostring(msg[8]), worldGen())
        return true
    end
    local s = {
        level = tonumber(msg[3]), exp = tonumber(msg[4]), cap = tonumber(msg[5]),
        skills = setOf(msg[6]), enh = pointsOf(msg[7] or ""),
    }
    if not (s.level and s.exp and s.cap) then return true end
    -- Only the host adds a guest's gain; everyone else takes the largest.
    local gain = tonumber(msg[9])
    if net.isHost() and msg.from and gain and gain > 0 and gain == math.floor(gain) then s.gain = gain end
    -- Kept apart from "pending", which the merge below goes on changing.
    if net.isHost() and msg.from then
        askers[msg.from] = { level = s.level, exp = s.exp, cap = s.cap, skills = setOf(msg[6]), enh = pointsOf(msg[7] or "") }
    end
    mergePending(s)
    return true
end

-- A new world in the same game run: a snapshot from the old world must not be
-- merged into the new one (the host loading an older save got it back).
function M.reset()
    pending, askers, lastSent, lastPoll = nil, {}, nil, 0
    XP.base, XP.seenAt, XP.ledger, XP.aheadAt = nil, nil, nil, nil
    vaultCheckedFor, vaultKnown, vaultPrint = nil, nil, nil
    M.playerMissing = false
    restored, firstSeen, lastSaved, pruned = false, nil, nil, false
    assetCache = {}
    bySkill = nil
end

return M
