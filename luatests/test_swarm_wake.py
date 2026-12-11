"""Players' report 2026-12-10: slime blobs on a ceiling never went for a
guest. The guest got a creature's sleeping flag only with its first line
(swn), so its copy slept on after the host's woke. A key sent asleep now
carries ",w" in the host's swp once awake, and the guest makes its copy
again awake."""

from test_swarm_guest import GUEST


def _guest(game):
    game.run(GUEST)
    game.run('''
        sleeping = {}
        local spawn = h.SpawnParticle
        function h:SpawnParticle(spec)
            local k = spawn(self, spec)
            sleeping[k] = spec.bSleeping
            return k
        end
        function swnSleeping(hk, x)
            swarms.handle({ "swn", "1", hk, "/Game/T.T", tostring(x), "0", "0", "0", "0", "0", "0", "0", "0", "1", "1", from = 1 })
        end
        scan()
    ''')


def test_a_copy_made_asleep_wakes_when_the_host_says_so(game):
    _guest(game)
    game.run('swnSleeping("900", 1000) scan()')
    k = game.eval("copyAt(1000)")
    assert game.eval("sleeping[%d]" % k) is True
    # The same place, still asleep at the host: nothing is made again.
    game.run('swarms.handle({ "swp", "1", "900=1000,0,0", from = 1 }) scan()')
    assert game.eval("copyAt(1000)") == k
    # Awake at the host: made again here, awake, at once.
    game.run('swarms.handle({ "swp", "1", "900=1000,0,0,w", from = 1 }) scan()')
    k2 = game.eval("copyAt(1000)")
    assert k2 != k and game.eval("sleeping[%d]" % k2) is False
    # Once only.
    game.run('swarms.handle({ "swp", "1", "900=1000,0,0,w", from = 1 }) scan()')
    assert game.eval("copyAt(1000)") == k2


def test_an_old_hosts_lines_still_move_copies(game):
    _guest(game)
    game.run('swnSleeping("901", 1000) scan()')
    game.run('swarms.handle({ "swp", "1", "901=4000,0,0;902=5,0,0", from = 1 }) clock = clock + 6 scan()')
    k = game.eval("copyAt(4000)")
    assert k is not None and game.eval("sleeping[%d]" % k) is True


def test_the_host_marks_a_key_sent_asleep_once_it_is_awake(game):
    from test_swarm_turns import HOST, _swp
    game.run(HOST)
    game.run('''
        asleep = { [5] = true }
        local get = h.GetParticle
        function h:GetParticle(k) local p = get(self, k) p.bSleeping = asleep[k] == true return p end
        clock = 100 swarms.tick()
    ''')
    assert any("5=100,200,300" in l and "5=100,200,300,w" not in l for l in _swp(game))
    game.run('asleep[5] = nil clock = 100.5 swarms.tick()')
    assert "5=100,200,300,w" in _swp(game)[-1]
    # Never asleep when sent: no mark.
    assert all("6=400,500,600,w" not in l for l in _swp(game))
