"""Frame codec between coopnet instances that both announced it (!caps|z1).

A frame is raw deflate with a preset dictionary: `\\x02` + dictionary id +
deflate. Each frame is compressed on its own (a new compressor per frame), so
every frame decodes without the ones before it: frames go unreliable too,
and a lost one must not break the next.

The dictionary holds the layout of the lines, not a world's ids: the line
heads with the wire prefix, the class path stems, a pos line with deck fields
and gait, a boat line, cflow/charge items. A world's own ids and paths still
compress inside a frame. Deflate reaches the end of the dictionary most
cheaply, so the most frequent material is last.

A dictionary is never changed once shipped: a new one gets a new id (and a
new cap, z2), or two builds would decode each other's frames wrongly.
"""
import zlib

MARK = b"\x02"
# Largest text a frame may unpack to: a raw frame is at most a few KB, a
# stranger's zip bomb must not be.
OUT_MAX = 64 * 1024

_D1 = b"".join((
    # Rare and long first.
    b"BlueprintGeneratedClass /Game/Blueprints/AI/Creatures/BP_NPC_Shark.BP_NPC_Shark_C|",
    b"/Game/Blueprints/AI/Swarm/BP_SwarmHandler.BP_SwarmHandler_C|",
    b"/Game/Blueprints/Modules/Utility/BP_Module_Anchor.BP_Module_Anchor_C|",
    b"/Game/Blueprints/Modules/Storage/BP_Module_BatterySmall.BP_Module_BatterySmall_C|",
    b"/Game/Blueprints/Interactives/Containers/BP_Inventory_PlayerBox_Small.BP_Inventory_PlayerBox_Small_C|",
    b"/Game/Maps/Main/Main.Main:PersistentLevel.BP_Module_|",
    b"/Game/Characters/Mannequins/Animations/Manny/|",
    b"*1zap|3061|/Game/VFX/Meshes/SM_Beam.SM_Beam|/Game/VFX/Materials/MI_Electric.MI_Electric|"
    b"12.0,-3.5,40.2,100.0,0.0,0.0,850.3,10.1,-2.2,100.0,0.0,0.0,1.0000,1.0000,1.0000,1.0000,0,1.0000,1.0000,1.0000\n",
    b"*1charge|4410|id1234567890=Electricity=150.0;id1234567891=Electricity=82.5;id1234567892=Fuel=10.0\n",
    b"*1cflow|4409|id1234567890:id1234567891=1.00=1;id1234567892:id1234567893=0.50=0\n",
    b"*2swp|5120|12=10234,-4521,-120;13=10240,-4530,-118;14=10251,-4502,-121\n",
    b"*1veh|4380|v1234567890|-12345.6|23456.7|-10.2|0.0|91.5|0.0|0|1234.567|\n",
    b"*1boat|4401|id1234567890|-12345.6|23456.7|-10.2|0.12|91.52|-0.31|120.5|-35.2|0.3|1.2|0|1|1234.567|0.000|0.000|0|"
    b"BP_Module_Anchor_C_1,BP_Module_Anchor_C_2|3|0\n",
    b"*3prop|4402|id1234567890|120.5|-35.2|40.0|0.0|91.5|0.0|id1234567891|1234.567|1\n",
    b"*1npc|4405|id1234567890|/Game/Blueprints/AI/Creatures/BP_NPC_Shark.BP_NPC_Shark_C|"
    b"-12345.6|23456.7|-310.2|91.5|0.0|1234.567|100.0|0.0\n",
    b"*2dron|4403|-12345.6|23456.7|310.2|0.0|91.5|0.0\n",
    b"*2anim|4404|350|0|0|S|0\n",
    b"*2amon|4406|/Game/Characters/Mannequins/Animations/Manny/AM_Swing.AM_Swing|1234.567\n",
    # Most frequent last: the position of every player, on deck and off.
    b"*2pos|4407|1234.567|-12345.6|23456.7|210.3|91.5|id1234567890|120.5|-35.2|40.0|91.5|350|0|0|-|0\n",
    b"*3pos|4408|1234.567|-12345.6|23456.7|210.3|91.5|||||||350|0|0|S|0\n",
))

ZDICTS = {1: _D1}
CAP = b"z1"


def encode(raw, dict_id=1):
    """The frame to send: compressed when that is shorter, else raw as it is.
    A frame over OUT_MAX (one long line) is left to the session's zlib path:
    the receiver would refuse to unpack it."""
    if len(raw) > OUT_MAX:
        return raw
    c = zlib.compressobj(1, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, ZDICTS[dict_id])
    z = c.compress(raw) + c.flush()
    if len(z) + 2 >= len(raw):
        return raw
    return MARK + bytes((dict_id,)) + z


def decode(frame):
    """The text of a compressed frame, or None for an unknown dictionary or a
    broken or oversized frame (from another computer: never an exception)."""
    if len(frame) < 3 or frame[:1] != MARK:
        return None
    zdict = ZDICTS.get(frame[1])
    if zdict is None:
        return None
    try:
        d = zlib.decompressobj(-15, zdict)
        out = d.decompress(frame[2:], OUT_MAX)
    except zlib.error:
        return None
    if d.unconsumed_tail or not d.eof:
        return None
    return out
