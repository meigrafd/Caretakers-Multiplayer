-- What a companion (the teddy a player builds) wears and carries. It runs in one
-- game and is shown in the others (npc.lua), and everybody can open it: what a
-- player put into it was in that player's game only, and gone with the copy.
-- Seen and solved first by Bemno (CoopSync 0.3.00-n10, bearbag.lua): all of it is
-- told by whoever changed it, and clothes go on and off by the game's own Wear and
-- TakeOff. The word that counts for each companion is in net.lua's store ("cbag"),
-- so one who joins has it, and of two changes at once every game keeps the same.
-- shortcut: the older of two changes within one way of a line is lost with what was
-- put in; changes only (as boxes.lua does) if two players ever do that.
local M = { EVERY = 0.5 }

local boxes, bag, npc = require("boxes"), require("peerinv"), require("npc")
local net, lobby
local log = require("log")
local known = {}        -- key -> { addr, sum = what it held when last looked, done = the word it was set to }
local at = -100

local function nameOf(slot) return slot.AssetName:ToString() end

local function worn(a)
    local out = {}
    a.EquipmentComponent.Items:ForEach(function(k, v) out[#out + 1] = { slot = k:get(), name = nameOf(v:get()) } end)
    table.sort(out, function(x, y) return x.slot < y.slot end)
    return out
end

local function sumOf(a)
    local parts = { bag.fingerprint(a.WeightInventory), bag.fingerprint(a.OutputInventory) }
    for _, w in ipairs(worn(a)) do parts[#parts + 1] = w.slot .. "=" .. w.name end
    return table.concat(parts, " ")
end

-- bag # its states # output # its states # clothes ("slot=item=state;...")
local function textOf(a)
    local paths = {}
    for p in pairs(boxes.counts(a.EquipmentComponent)) do paths[p:match("[^%.]+$")] = p end
    local states, clothes = bag.slotStates(a.EquipmentComponent), {}
    for _, w in ipairs(worn(a)) do
        local p = paths[w.name:match("[^%.:]+$")]
        if p then clothes[#clothes + 1] = w.slot .. "=" .. p .. "=" .. ((states[w.name] or {})[1] or "") end
    end
    local parts = {}
    for _, inv in ipairs({ a.WeightInventory, a.OutputInventory }) do
        parts[#parts + 1] = boxes.encode(boxes.counts(inv))
        parts[#parts + 1] = bag.encodeStates(bag.slotStates(inv))
    end
    parts[#parts + 1] = table.concat(clothes, ";")
    return table.concat(parts, "#")
end

local function dress(a, clothes)
    local want, inv = {}, a.WeightInventory
    for slot, path, state in clothes:gmatch("(%d+)=([^=;]+)=([^;]*)") do want[tonumber(slot)] = { path = path, state = state } end
    for _, w in ipairs(worn(a)) do
        local t = want[w.slot]
        if t and t.path:match("[^%.]+$") == w.name:match("[^%.:]+$") then want[w.slot] = nil
        else a:TakeOff(w.slot, inv) end
    end
    for _, t in pairs(want) do
        local before = bag.slotKeys(inv)
        if boxes.apply(inv, { [t.path] = 1 }) == 0 then
            inv.Items:ForEach(function(k, v)
                local slot = k:get()
                if before[slot] then return end
                before[slot], t.at, t.name = true, slot, nameOf(v:get())
            end)
            if t.at then
                if t.state ~= "" then bag.writeStates(inv, { [t.name] = { t.state } }, { [t.at] = true }) end
                a:Wear(inv, t.at)
            end
        end
    end
end

local function put(key, a, text)
    local f = {}
    for part in (text .. "#"):gmatch("([^#]*)#") do f[#f + 1] = part end
    -- Clothes first: what is taken off lands in the bag, which is set after.
    dress(a, f[5] or "")
    for i, inv in ipairs({ a.WeightInventory, a.OutputInventory }) do
        local short = boxes.apply(inv, (boxes.diff(boxes.counts(inv), boxes.decode(f[i * 2 - 1]))))
        if short > 0 then log.warn("companion bag: %d things did not go in or out", short) end
        local states = bag.decodeStates(f[i * 2])
        bag.writeStates(inv, states)
        bag.writeLater(states, function()
            local b = npc.copyFor(key)
            return b and b:IsValid() and (i == 1 and b.WeightInventory or b.OutputInventory) or nil
        end)
    end
end

local function look(key, a, runs)
    local k, word = known[key], net.stateValue("cbag", key)
    local addr = a:GetAddress()
    if not k or k.addr ~= addr then
        k = { addr = addr, sum = sumOf(a) }
        known[key] = k
        -- Nobody has said anything yet: the game it runs in does, if it has something.
        if not word and runs and k.sum:find("[1-9]") then k.sum = "" end
    end
    if word and word ~= k.done then
        k.done = word
        put(key, a, word)
        k.sum = sumOf(a)
        log.debug("companion bag: %s as another player has it: %s", key, k.sum)
        return
    end
    local sum = sumOf(a)
    if sum == k.sum then return end
    k.sum, k.done = sum, textOf(a)
    net.send("cbag", key, k.done)
    log.debug("companion bag: %s changed here: %s", key, sum)
end

function M.tick(t)
    if t - at < M.EVERY then return end
    at = t
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    npc.eachCompanion(function(key, a, runs)
        local ok, err = pcall(look, key, a, runs)
        if not ok then require("faults").fold("companion-bag", "companion bag error", err) end
    end)
end

function M.handle(msg) return msg[1] == "cbag" end      -- net.lua has noted the word already
function M.init(netModule, lobbyModule, logFn) net, lobby, log = netModule, lobbyModule, log.of(logFn) end
function M.reset() known, at = {}, -100 end

return M
