-- A colour for every player (user 2026-12-16): the name above the head and the
-- marker (marks.lua). The host gives them out and keeps who had which, so a
-- player who comes back has the old colour, and everyone sees the same one:
-- it goes to the guests in the roster line (lobby.lua).
--
-- Kept in the host's state.json ("playerColors", store.lua) by the player's
-- Steam id; on a LAN, where the address changes, by the name.
local store = require("store")
local M = {}

-- One for each player of a full session, told apart on sea, sky and steel.
-- Violet is a deep one: the lighter (180, 125, 255) looked like pink in the
-- game (user 2026-12-16).
-- Text key and 0-255 RGB.
M.LIST = {
    { key = "mp_c_yellow", 255, 214, 64 },
    { key = "mp_c_green", 80, 220, 100 },
    { key = "mp_c_orange", 255, 140, 40 },
    { key = "mp_c_blue", 90, 190, 255 },
    { key = "mp_c_pink", 255, 90, 200 },
    { key = "mp_c_red", 255, 70, 60 },
    { key = "mp_c_violet", 125, 80, 255 },
    { key = "mp_c_white", 245, 245, 245 },
}
local SECTION = "playerColors"

local function valid(i)
    i = tonumber(i)
    return i and M.LIST[i] and math.floor(i) or nil
end
M.valid = valid

-- What a player is remembered by; nil while a LAN player has no name yet.
function M.keyOf(slot, p)
    if slot == 1 then return "host" end
    local link = tostring(p.link or "")
    if link:match("^%d+$") then return link end
    if p.name and p.name ~= "" then return "name:" .. p.name end
end

-- A colour for a newcomer: the remembered one unless someone here has it, else
-- a free one, first of those nobody is remembered by.
local function pick(key, taken)
    local was = valid(store.getIn(SECTION, key))
    if was and not taken[was] then return was end
    local known = {}
    local all = store.get(SECTION)
    for _, i in pairs(type(all) == "table" and all or {}) do known[i] = true end
    local free
    for i = 1, #M.LIST do
        if not taken[i] then
            if not known[i] then return i end
            free = free or i
        end
    end
    return free
end

-- Host: every player of lobby.players (slot -> { name, link, colour }) without
-- a colour gets one. Who has one keeps it for the session, also when a LAN
-- player changes the name: the new name is remembered with it.
function M.assign(players)
    local taken, slots = {}, {}
    for slot, p in pairs(players) do
        slots[#slots + 1] = slot
        if p.colour then taken[p.colour] = true end
    end
    table.sort(slots)
    for _, slot in ipairs(slots) do
        local p = players[slot]
        local key = M.keyOf(slot, p)
        if key and p.colourKey ~= key then
            if not p.colour then
                p.colour = pick(key, taken)
                if p.colour then taken[p.colour] = true end
            end
            if p.colour then
                p.colourKey = key
                -- Met with the own colour taken by someone else: that one stays
                -- remembered, this is only for now.
                if not valid(store.getIn(SECTION, key)) then store.setIn(SECTION, key, p.colour) end
            end
        end
    end
end

-- Host: a player's own choice (the Settings page, lobby.lua "colour"). Taken
-- only while nobody else in the session has it; then it is also what this
-- player is remembered by. Returns true, or false and the slot that has it.
function M.choose(players, slot, want)
    want = valid(want)
    local p = players[slot]
    if not (want and p) then return false end
    for s, o in pairs(players) do
        if s ~= slot and o.colour == want then return false, s end
    end
    p.colour = want
    local key = M.keyOf(slot, p)
    if key then
        p.colourKey = key
        store.setIn(SECTION, key, want)
    end
    return true
end

-- The colour of a slot: its own, or one by the slot until it has come.
function M.of(slot, p)
    return valid(p and p.colour) or (slot - 1) % #M.LIST + 1
end

return M
