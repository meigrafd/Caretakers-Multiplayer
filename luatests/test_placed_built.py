"""placed.lua, a thing the game builds on after it was sent: a mounted cable
goes out a second after it is confirmed, its sections are built after that.
The record the game keeps is written once and then only by a save, so the
progress never went out; a guest's cables stayed half built in the other
games (reports 20261219-005301: 2 of 5 sections at the host, and so in the
save the next joiner loaded)."""
from test_placed import g, _sent, _fields, _settle  # noqa: F401

FRESH = '''
ANEW, anewAsked = {}, 0
do
    local native = package.loaded.native
    local stored = native.saveBytes
    -- Written anew (third argument): the game's record of now replaces the kept one.
    native.saveBytes = function(s, c, fresh)
        if fresh then
            anewAsked = anewAsked + 1
            if ANEW[c.addr] then RECORD[c.addr] = ANEW[c.addr] end
        end
        return stored(s, c)
    end
end
'''


def _laid(g, sections=0):
    g.run(FRESH)
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1") a.BuiltSections = %d' % sections)
    _settle(g)
    assert len(_sent(g)) == 1


def test_a_cable_built_further_goes_out_again_with_its_record_of_now(g):
    _laid(g)
    g.run('a.BuiltSections = 2 ANEW[a.pc.addr] = "\\1\\2"')
    g.step(1.2)
    g.step(1.2)
    assert len(_sent(g)) == 2 and _fields(_sent(g)[1])[12] == "0102"
    g.step(1.2)
    g.step(1.2)
    assert len(_sent(g)) == 2                    # once: nothing more was built


def test_it_waits_until_the_building_stands_still(g):
    _laid(g)
    for n in (1, 2, 3):
        g.run('a.BuiltSections = %d ANEW[a.pc.addr] = "\\1\\%d"' % (n, n + 1))
        g.step(1.2)
        assert len(_sent(g)) == 1                # a section each second: not one send per section
    g.step(1.2)
    assert len(_sent(g)) == 2 and _fields(_sent(g)[1])[12] == "0104"


def test_a_save_in_the_same_second_does_not_swallow_it(g):
    _laid(g)
    g.run('SINCE = 0.3 function SUB:GetTimeSinceLastSave() return SINCE end')
    g.run('a.BuiltSections = 2 ANEW[a.pc.addr] = "\\1\\2"')
    g.step(1.2)
    g.step(1.2)
    assert len(_sent(g)) == 2


def test_a_thing_that_is_not_built_in_steps_is_never_written_anew(g):
    g.run(FRESH)
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1")')
    _settle(g)
    for _ in range(4):
        g.step(1.2)
    assert g.eval("anewAsked") == 0 and len(_sent(g)) == 1


def test_a_cable_that_went_out_and_is_not_built_further_is_not_written_anew(g):
    _laid(g, sections=2)
    for _ in range(4):
        g.step(1.2)
    # Once, for the line it went out with; never after that.
    assert g.eval("anewAsked") == 1 and len(_sent(g)) == 1


def test_a_cable_finished_before_it_goes_out_goes_out_finished(g):
    """The record the game keeps is of the first look, a second after the
    cable was laid; a short one is finished in the second after that. It went
    out as 1 of 2 sections and, the number noted being 2 already, was never
    sent again: a guest's thin cables lay half built in the host's game for
    ten minutes (user 2026-12-19, 23:15)."""
    g.run(FRESH)
    g.run('a = place("BP_MountedCable_Electric_Thin_C", NEW_ID, "\\1") a.BuiltSections = 1')
    g.step(1.2)                                  # the first look: the game writes its record
    g.run('a.BuiltSections = 2 ANEW[a.pc.addr] = "\\1\\2"')
    _settle(g)
    assert len(_sent(g)) == 1 and _fields(_sent(g)[0])[12] == "0102"
    for _ in range(4):
        g.step(1.2)
    assert len(_sent(g)) == 1
