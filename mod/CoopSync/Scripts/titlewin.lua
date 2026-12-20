-- The title screen's Multiplayer window: its Join and Host pages (the window
-- itself, and its Friends, Settings and Help pages: mpwindow.lua). Each page
-- is { id, tab, build, refresh, default, act }; build and act get the window
-- S, and mpwindow.kit() has the building blocks.
--
-- Join: friends hosting, hosts on the local network, and what the old
-- multiplayer page said on top (an update, the host's mods, an invite, the
-- status line). The first button follows the selected row (Join, Get update,
-- Restart, Show mods); "Join by IP" is for a host not in the list and goes
-- when a Steam host is selected (user 2026-12-09).
-- Host: the ten slots, the autosaves, worlds with a name of their own and the
-- singleplayer saves; the buttons follow the selection (an empty slot, a
-- world, a singleplayer save).
local M = {}
local T = require("text")

local function kit() return require("mpwindow").kit() end
local function friends() return require("friends") end
local function menu() return require("menu") end

local function sameVersion(v, lobby)
    return v == nil or v == "" or v == lobby.VERSION
end

-- The host's row names a release (builds from 0.3.35 on) that is not ours.
local function otherRelease(r, lobby)
    return r.release ~= nil and r.release ~= "" and r.release ~= lobby.release()
end

-- Whether a host's row can be joined: room left, and a LAN host that says how
-- many play (one that does not is the older two-player mod) and names a
-- version. Another version is no reason to keep the player out: the host
-- settles who fits when the join arrives, and offers its own copy with the
-- refusal (hostupdate.lua). Up to 0.3.35 the button was off for another
-- protocol version, so that offer could never be asked for: a guest on
-- 0.3.35 could not join a host on 0.3.36 at all (user 2026-12-20).
function M.canJoin(d)
    return not d.full and not d.unknown and d.version ~= "?"
end

----------------------------------------------------------------------------
-- Join

-- The LAN host this game joined last: a player who fell out still holds its
-- slot there until the host times it out, so a full one is offered anyway
-- (menu.lua before 0.3.27).
local lastLan = nil

local function hostRows(lobby)
    local out = {}
    local fr = friends()
    for _, e in ipairs(fr.list()) do
        local s = fr.statusOf(e)
        if e.state == "ok" and (s == "host" or s == "full") then
            out[#out + 1] = { kind = "friend", id = e.id, name = e.name, world = e.world or "",
                full = s == "full", version = e.version, release = e.release }
        end
    end
    local lan = {}
    for _, l in ipairs(lobby.lanList()) do
        local known = l.players and l.max
        -- A LAN host that names no version is not one to join (menu.lua).
        lan[#lan + 1] = { kind = "lan", addr = l.addr, name = l.name, world = l.world,
            version = l.version ~= "" and l.version or "?",
            players = l.players, max = l.max,
            full = known and l.players >= l.max and l.addr ~= lastLan, unknown = not known }
    end
    return out, lan
end

-- The rows under "Notes": what the old page showed above and below its
-- servers. Each { kind, label, value, help } or a plain line (kind "line").
local function notes(lobby)
    local out = {}
    local m = menu()
    local upd = m.updateState()
    if upd.version then
        local v
        if upd.ready then v = T("mp_upd_ready")
        elseif upd.pct then v = T("update_downloading", upd.pct)
        elseif upd.failed then v = T("mp_upd_failed")
        else v = upd.version end
        out[#out + 1] = { kind = "update", label = T("mp_update"), value = v, help = T("mp_d_update", upd.version) }
    end
    local modsync = require("modsync")
    if modsync.pending() or modsync.busy() then
        out[#out + 1] = { kind = "mods", label = T("mp_mods"), value = modsync.summary(), help = T("mp_d_mods") }
    elseif modsync.notice() then
        out[#out + 1] = { kind = "line", label = T(modsync.notice()) }
    end
    if modsync.toRestart() then
        out[#out + 1] = { kind = "restart", label = T("mp_mods"), value = T("mods_restart"), help = T("mp_d_restart") }
    end
    local inv = friends().invite()
    if inv then
        local name = friends().inviteName(inv) or inv.id
        out[#out + 1] = { kind = "invite", label = T("mp_invite_from"), value = name, help = T("mp_d_invite_from", name) }
    end
    local status = lobby.statusText()
    if friends().message then status = friends().message end
    if status ~= "" then out[#out + 1] = { kind = "line", label = status } end
    if lobby.modWarning then out[#out + 1] = { kind = "line", label = T("mods_differ", lobby.modWarning) } end
    return out
end

-- Name on top, then where, how many and how (user 2026-12-09): the world,
-- the players, Steam or LAN, the ping. What a host does not tell (a friend's
-- player count, any ping) is left out.
local function hostHelp(r, lobby)
    local K = kit()
    local lines = { r.world ~= "" and r.world or T("mp_j_noworld") }
    if r.players and r.max then
        lines[#lines + 1] = T("mp_j_players", r.players, r.max)
    elseif r.full then
        lines[#lines + 1] = T("mp_j_full")
    end
    lines[#lines + 1] = T(r.kind == "lan" and "mp_j_via_lan" or "mp_j_via_steam")
    if r.ping then lines[#lines + 1] = T("mp_j_ping", r.ping) end
    -- Another build can be joined all the same: the host then offers its own
    -- copy (hostupdate.lua). A host from 0.3.36 on names its release to
    -- friends, an older one its protocol version as well.
    if otherRelease(r, lobby) then
        lines[#lines + 1] = T("mp_j_release", r.release, lobby.release())
    elseif not sameVersion(r.version, lobby) then
        lines[#lines + 1] = T("mp_d_f_version", r.version, lobby.VERSION)
    end
    return K.upper(r.name), table.concat(lines, "\n")
end

local function hostValue(r, lobby)
    local v = r.world
    if r.players and r.max then v = T("mp_j_value_n", r.world, r.players, r.max) end
    if r.full then v = T("mp_j_value_full", r.world) end
    if otherRelease(r, lobby) then v = v .. " · " .. T("mp_f_ver", r.release)
    elseif not sameVersion(r.version, lobby) then v = v .. " · " .. T("other_version", r.version ~= "" and r.version or "?") end
    return v
end

local function joinSig(lobby)
    local parts = {}
    local hosts, lan = hostRows(lobby)
    for _, r in ipairs(hosts) do parts[#parts + 1] = r.id .. "=" .. hostValue(r, lobby) end
    for _, r in ipairs(lan) do parts[#parts + 1] = r.addr .. "=" .. hostValue(r, lobby) end
    for _, n in ipairs(notes(lobby)) do parts[#parts + 1] = n.kind .. "=" .. n.label .. "=" .. (n.value or "") end
    return table.concat(parts, "\n")
end

local function fillJoin(S)
    local K = kit()
    local lobby = K.lobby
    local list = S.lists.join
    local keep = S.ui.clear(list, "join")
    local function sameRow(d)
        return keep and keep.kind == d.kind and keep.id == d.id and keep.addr == d.addr
    end
    local hosts, lan = hostRows(lobby)
    S.ui.section(list, T("mp_sec_hosting"))
    if #hosts == 0 then S.ui.entry(list, T("mp_no_hosting"), "") end
    for _, r in ipairs(hosts) do
        local w = S.ui.row(list, "join", r.name, hostValue(r, lobby), r, function() return hostHelp(r, lobby) end)
        if sameRow(r) then K.selectRow(S, w) end
    end
    if #lan > 0 then
        S.ui.section(list, T("mp_sec_lan"))
        for _, r in ipairs(lan) do
            local w = S.ui.row(list, "join", r.name, hostValue(r, lobby), r, function() return hostHelp(r, lobby) end)
            if sameRow(r) then K.selectRow(S, w) end
        end
    end
    local ns = notes(lobby)
    if #ns > 0 then
        S.ui.section(list, T("mp_sec_notes"))
        for _, n in ipairs(ns) do
            if n.kind == "line" then
                S.ui.entry(list, n.label, "")
            else
                local w = S.ui.row(list, "join", n.label, n.value or "", { kind = n.kind },
                    function() return K.upper(n.label), n.help or "" end)
                if sameRow({ kind = n.kind }) then K.selectRow(S, w) end
            end
        end
    end
    S.sigs.join = joinSig(lobby)
end

-- What the first button does for the selected row, and whether it can now.
local function joinAction(S, lobby)
    local d = kit().selected(S, "join")
    if not d then return "join", false end
    if d.kind == "friend" or d.kind == "lan" then
        return "join", M.canJoin(d)
    elseif d.kind == "invite" then
        return "join", true
    elseif d.kind == "update" then
        local upd = menu().updateState()
        if upd.ready then return "restart", true end
        return "update", upd.pct == nil
    elseif d.kind == "mods" then
        return "mods", true
    elseif d.kind == "restart" then
        return "restart", true
    end
    return "join", false
end

local JOIN_LABEL = { join = "mp_join", update = "mp_upd_get", restart = "mp_restart", mods = "mp_mods_show" }

local function refreshJoin(S)
    local K = kit()
    local lobby = K.lobby
    if joinSig(lobby) ~= S.sigs.join then fillJoin(S) end
    local what, can = joinAction(S, lobby)
    if S.joinWhat ~= what then
        S.joinWhat = what
        pcall(function() S.btn.join:SetText(FText(T(JOIN_LABEL[what])), 0) end)
    end
    K.enable(S.btn.join, can)
    local d = K.selected(S, "join")
    -- By address only for a host not in the list.
    K.showButton(S.btn.joinip, not (d and d.kind == "friend"))
end

local function buildJoin(S, ui, list)
    S.lists.join = list
    fillJoin(S)
    ui.buttons({
        { label = "mp_join", d = "mp_d_join_btn", action = "join", keep = "join", width = 260 },
        { label = "mp_join_ip", d = "mp_d_join_ip", action = "joinip", keep = "joinip", width = 260 },
    })
end

local function actJoin(S, action, over)
    local K = kit()
    local lobby = K.lobby
    if action == "joinip" then
        K.askText(S, T("mp_join_ip"), T("mp_join_ip_q"), "ip_hint", lobby.loadLastIp(), 60, function(text)
            K.close("start")
            lobby.joinIp(text)
        end)
        return
    end
    if action ~= "join" then return end
    local what, can = joinAction(S, lobby)
    if not can then return end
    local d = K.selected(S, "join")
    if what == "update" then
        menu().getUpdate()
        K.show(S, K.upper(T("mp_update")), T("mp_upd_started"))
        S.pinnedOn = over
    elseif what == "restart" then
        K.close("start")
        if d.kind == "update" then menu().installUpdate() else menu().restartGame() end
    elseif what == "mods" then
        menu().showMods()
        K.close("start")
    elseif d.kind == "invite" then
        K.close("start")
        friends().joinInvite()
    elseif d.kind == "friend" then
        K.log("Multiplayer window: joining %s", d.id)
        K.close("start")
        lobby.join(d.id)
    elseif d.kind == "lan" then
        K.log("Multiplayer window: joining LAN host %s", d.addr)
        lastLan = d.addr
        K.close("start")
        lobby.join("lan:" .. d.addr)
    end
end

M.JOIN = {
    id = "join", tab = function() return T("mp_tab_join") end,
    build = buildJoin, refresh = refreshJoin, act = actJoin,
    double = function(_, d) return (d.kind == "friend" or d.kind == "lan" or d.kind == "invite") and "join" or nil end,
    default = function() return T("mp_d_join") end,
}

----------------------------------------------------------------------------
-- Host

local function slotOf(name)
    local n = tonumber((name or ""):match("^[Ss]lot(%d+)$"))
    return n and n >= 1 and n <= kit().SLOTS and n or nil
end

local function firstFreeSlot(lobby)
    local used = {}
    for _, w in ipairs(lobby.worlds) do
        local n = slotOf(w.name)
        if n then used[n] = true end
    end
    for i = 1, kit().SLOTS do if not used[i] then return i end end
end

local function hostSig(lobby)
    local parts = {}
    for _, w in ipairs(lobby.worlds) do parts[#parts + 1] = w.name .. "@" .. tostring(w.time) end
    table.sort(parts)
    for _, s in ipairs(lobby.spSlots or {}) do parts[#parts + 1] = "sp" .. s.index .. "@" .. tostring(s.time) end
    return table.concat(parts, ",")
end

local function fillHost(S)
    local K = kit()
    local lobby = K.lobby
    local list = S.lists.host
    local keep = S.ui.clear(list, "host")
    local function restore(w, d)
        if keep and keep.kind == d.kind and keep.name == d.name and keep.n == d.n and keep.index == d.index then
            K.selectRow(S, w)
        end
    end
    S.ui.section(list, T("mp_sec_slots"))
    for n = 1, K.SLOTS do
        local w = K.slotWorld(n)
        local d = { kind = w and "world" or "empty", n = n, name = w and w.name or nil }
        local label = T("slot_name", n)
        local row = S.ui.row(list, "host", label, w and (w.time and K.when(w.time) or "") or T("empty"), d, function()
            if not w then return K.upper(label), T("mp_d_host_empty") end
            return K.upper(label), T("mp_d_host_world", w.time and K.when(w.time) or "?")
        end)
        restore(row, d)
    end
    local autos = lobby.autosaves()
    if #autos > 0 then
        S.ui.section(list, T("mp_sec_autos"))
        for _, w in ipairs(autos) do
            local label = T("mp_auto_of", lobby.displayName(K.originName(w.name)))
            local d = { kind = "auto", name = w.name }
            local row = S.ui.row(list, "host", label, w.time and K.when(w.time) or "", d, function()
                return K.upper(label), T("mp_d_host_auto", w.time and K.when(w.time) or "?")
            end)
            restore(row, d)
        end
    end
    local others = {}
    for _, w in ipairs(lobby.worlds) do
        if not slotOf(w.name) and not lobby.isAuto(w.name) then others[#others + 1] = w end
    end
    if #others > 0 then
        S.ui.section(list, T("mp_sec_others"))
        for _, w in ipairs(others) do
            local d = { kind = "other", name = w.name }
            local row = S.ui.row(list, "host", w.name, w.time and K.when(w.time) or "", d, function()
                return K.upper(w.name), T("mp_d_host_other", w.time and K.when(w.time) or "?")
            end)
            restore(row, d)
        end
    end
    if #(lobby.spSlots or {}) > 0 then
        S.ui.section(list, T("mp_sec_sp"))
        for _, s in ipairs(lobby.spSlots) do
            local d = { kind = "sp", index = s.index }
            local label = T("mp_sp_slot", s.index)
            local row = S.ui.row(list, "host", label, s.time and K.when(s.time) or "", d, function()
                return K.upper(label), T("mp_d_host_sp")
            end)
            restore(row, d)
        end
    end
    S.sigs.host = hostSig(lobby)
end

-- Which buttons a selection gets (the rest are taken out of the row).
local function hostButtons(d, lobby)
    local steam = not lobby.noSteam
    if not d then return { online = steam, lan = true, delete = true } end
    if d.kind == "empty" then return { newonline = steam, newlan = true } end
    if d.kind == "sp" then return { import = true } end
    return { online = steam, lan = true, toslot = d.kind ~= "world", rename = d.kind == "other", delete = true }
end

local HOST_KEYS = { "online", "lan", "newonline", "newlan", "toslot", "rename", "import", "delete" }

local function refreshHost(S)
    local K = kit()
    local lobby = K.lobby
    if hostSig(lobby) ~= S.sigs.host then fillHost(S) end
    local d = K.selected(S, "host")
    local on = hostButtons(d, lobby)
    for _, k in ipairs(HOST_KEYS) do
        K.showButton(S.btn[k], on[k] or false)
        K.enable(S.btn[k], d ~= nil)
    end
    if d and (d.kind == "auto" or d.kind == "other") then K.enable(S.btn.toslot, firstFreeSlot(lobby) ~= nil) end
    if d and d.kind == "sp" then K.enable(S.btn.import, firstFreeSlot(lobby) ~= nil) end
end

local function buildHost(S, ui, list)
    S.lists.host = list
    kit().lobby.refresh()
    fillHost(S)
    ui.buttons({
        { label = "mp_host_online", d = "mp_d_host_online", action = "online", keep = "online", width = 220 },
        { label = "mp_host_lan", d = "mp_d_host_lan", action = "lan", keep = "lan", width = 220 },
        { label = "mp_new_online", d = "mp_d_new_online", action = "newonline", keep = "newonline", width = 260 },
        { label = "mp_new_lan", d = "mp_d_new_lan", action = "newlan", keep = "newlan", width = 260 },
        { label = "mp_to_slot", d = "mp_d_to_slot", action = "toslot", keep = "toslot", width = 220 },
        { label = "mp_rename", d = "mp_d_rename", action = "rename", keep = "rename", width = 170 },
        { label = "mp_import", d = "mp_d_import", action = "import", keep = "import", width = 300 },
        { label = "mp_delete", d = "mp_d_host_delete", action = "delete", keep = "delete", width = 150 },
    })
end

local function labelOf(d, lobby)
    if d.n then return T("slot_name", d.n) end
    if d.kind == "sp" then return T("mp_sp_slot", d.index) end
    return lobby.displayName(d.name)
end

local function actHost(S, action, over)
    local K = kit()
    local lobby = K.lobby
    local d = K.selected(S, "host")
    if not d then return end
    local label = labelOf(d, lobby)
    local function said(text)
        K.show(S, K.upper(label), text)
        S.pinnedOn = over
    end
    if (action == "online" or action == "lan") and d.name then
        K.log("Multiplayer window: hosting %s (%s)", d.name, action)
        -- "host": the menu under it stays hidden until the world loads (its
        -- fallback row showed for a moment, user 2026-12-09).
        K.close("host")
        lobby.host(d.name, action)
    elseif (action == "newonline" or action == "newlan") and d.kind == "empty" then
        K.close("host")
        lobby.newWorld("Slot" .. d.n, action == "newonline" and "online" or "lan")
    elseif action == "toslot" and d.name then
        local free = firstFreeSlot(lobby)
        if not free then return end
        if lobby.renameWorld(d.name, "Slot" .. free) then
            said(T("mp_moved", label, free))
            lobby.refresh()
        else
            said(lobby.statusText())
        end
    elseif action == "rename" and d.kind == "other" then
        local old = d.name
        K.askText(S, label, T("mp_rename_q", label), "name_hint", old, 40, function(text)
            if lobby.renameWorld(old, text) then
                lobby.refresh()
                K.show(S, K.upper(label), T("mp_renamed", label, text))
            else
                K.show(S, K.upper(label), lobby.statusText())
            end
        end)
    elseif action == "import" and d.kind == "sp" then
        local free = firstFreeSlot(lobby)
        if not free then return end
        local index = d.index
        K.ask(S, label, T("mp_import_q", index, free), "mp_import_yes", function()
            if lobby.import(index, "Slot" .. free) then
                K.show(S, K.upper(label), T("mp_importing", index, free))
            else
                K.show(S, K.upper(label), lobby.statusText())
            end
        end)
    elseif action == "delete" and d.name then
        local name = d.name
        K.ask(S, label, T("mp_delete_q", label), "mp_delete_yes", function()
            K.log("Multiplayer window: deleting %s", name)
            lobby.deleteWorld(name)
            lobby.refresh()
            K.show(S, K.upper(label), T("mp_deleted", label))
        end)
    end
end

M.HOST = {
    id = "host", tab = function() return T("mp_tab_host") end,
    build = buildHost, refresh = refreshHost, act = actHost,
    default = function() return T("mp_d_host") end,
}

return M
