"""Errors in the send paths of vehicles, boat levers and egg sacks (audit
#70): each was caught in its own pcall and thrown away, so a vehicle whose
veh line failed every tick left no line in the log. They are folded into
faults.lua where they are caught now: one line, then counted."""
import pathlib
import re

from test_vehicle_lane import SETUP as VEHICLES

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts"

FAULTS = '''
FAULT_LOG = {}
faults = require("faults")
faults.init(function(fmt, ...) FAULT_LOG[#FAULT_LOG + 1] = string.format(fmt, ...) end)
'''


def _log(game):
    return list(game.eval("FAULT_LOG").values())


def test_a_failing_vehicle_send_is_folded_and_the_other_vehicle_goes_on(game):
    game.run(VEHICLES)
    game.run(FAULTS)
    game.run('''
        cart = { pos = { X = 500, Y = 0, Z = 0 } }
        for k, v in pairs(gyro) do if type(v) == "function" then cart[k] = v end end
        function cart:GetFullName() return "Cart /Game/L.L:PersistentLevel.Cart_1" end
        function cart:GetAddress() return 8192 end
        function cart:GetComponentByClass() return { IsValid = function() return true end, PersistentUniqueId = 10 } end
        objects["/Game/L.L:PersistentLevel.Cart_1"] = cart
        FindObjects = function() return { gyro, cart } end
        PAWN = cart
        vehicles.init(fakeNet, function() end, function() return { Pawn = PAWN } end, function() return clock end, {})
        vehicles.tick()                       -- drives the cart
        clock = clock + 1 PAWN = gyro vehicles.tick()   -- now the gyro; the cart is still its own
        function gyro:K2_GetActorLocation() error("vehicles.lua: broken") end
        sent = {}
    ''')
    for _ in range(50):
        game.run('clock = clock + 0.05 vehicles.sendOwned()')
        game.clock += 0.05
    lines = _log(game)
    assert len(lines) == 1 and lines[0].startswith("vehicle send error: ")
    assert game.eval('faults.repeats()') == "vehicle send error x49"
    assert "vehicle send error x50" in game.eval('faults.describeErrors()')
    assert game.eval('#sent') >= 1                # the cart's line still went


OCEAN = '''
clock = 100
sent = {}
fakeNet = { HOST = 1, send = function(kind, ...) sent[#sent + 1] = kind end }
PROPS = { findById = function() error("props: broken") end, isCopy = function() return false end,
    sentDrops = {}, claimedPaths = {}, markOwn = function() end, wire = function(id) return id end }
ocean = require("ocean")
ocean.init(fakeNet, function() end, function() return {} end, function() return clock end, PROPS, false)
'''


def test_a_failing_sack_line_at_a_guest_is_folded(game):
    game.run(OCEAN)
    game.run(FAULTS)
    for _ in range(3):
        game.run('ocean.handle({ "sackp", "1", "s1:1:2:3;s2:4:5:6", from = 1 })')
    lines = _log(game)
    assert len(lines) == 1 and lines[0].startswith("egg sack error: ")
    assert game.eval('faults.repeats()') == "egg sack error x5"


# boat.lua cannot be loaded offline: its send paths are checked in the source.
# A pcall there whose result is thrown away hides a failing send.

def _body(src, name):
    m = re.search(r"\nlocal function " + name + r"\(.*?\n(.*?)\nend\n", src, re.S)
    assert m, name
    return m.group(1)


def test_boat_send_paths_keep_their_errors():
    src = (SCRIPTS / "boat.lua").read_text(encoding="utf-8").replace("\r\n", "\n")
    # Bare pcall statements (result not taken) of the lever and hold paths.
    for call in ("pcall(applyControls)", "pcall(sendControls)", "pcall(updateHold, key, actor, true)"):
        for line in src.splitlines():
            if call in line:
                assert re.search(r"(local\s+\w+\s*,\s*\w+\s*=\s*|=\s*)" + re.escape(call), line), line
    levers = _body(src, "controlLevers")
    assert "for _, sw in ipairs" in levers
    assert re.search(r"local\s+okL\w*\s*,\s*\w+\s*=\s*pcall\(function\(\)", levers), "controlLevers' inner pcall"
    follow = _body(src, "followAll")
    assert 'log("boat follow error' not in follow and "faults\").fold" in follow


def test_the_new_labels_are_english():
    # The loglang translation layer is gone: the modules write the English
    # labels themselves. Each label its send path folds under is there as a
    # literal (checked in the source, as above: boat.lua cannot be loaded).
    for fname, label in [
        ("vehicles.lua", "vehicle send error"),
        ("ocean.lua", "egg sack error"),
        ("boat.lua", "boat lever error"),
        ("boat.lua", "boat follow error"),
        ("boat.lua", "boat mooring error"),
    ]:
        src = (SCRIPTS / fname).read_text(encoding="utf-8")
        assert f'"{label}"' in src, label
