"""bench/bots.py against a LAN host: a real Bridge here, the mod's host side
played by the test. One bot, a coopnet of its own in a subprocess."""
import pathlib
import sys
import time

import coopnet
import lan

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))
import bots  # noqa: E402


class HostLua:
    """Reads the host's in.log and writes its out.log like lobby.lua would."""

    def __init__(self, bridge):
        self.b, self.offset, self.seq, self.lines = bridge, 0, 0, []

    def write(self, line):
        self.seq += 1
        dest, _, rest = line.partition("|") if line.startswith("@") else ("", "", line)
        kind, _, fields = rest.partition("|")
        text = f"{kind}|{self.seq}" + (f"|{fields}" if fields else "")
        with open(self.b.out_path, "ab") as f:
            f.write(((dest + "|") if dest else "").encode() + text.encode() + b"\n")

    def read(self):
        data = open(self.b.in_path, "rb").read()
        end = data.rfind(b"\n") + 1
        new = data[self.offset:end].decode("utf-8").splitlines()
        self.offset = end
        self.lines += new
        return new


def test_bot_joins_loads_moves_answers_and_is_kicked(tmp_path):
    world = tmp_path / "hs" / "world.sav"    # in the host's Coop folder
    world.parent.mkdir()
    world.write_bytes(b"save" * 5000)
    (tmp_path / "host").mkdir()
    host = coopnet.Bridge(str(tmp_path / "host"), coopnet.UdpLink(0), str(tmp_path / "hs"),
                          lan=lan.LanLink(game_port=47270, listen_port=47271, announce_to=("127.0.0.1", 47272)))
    lua = HostLua(host)
    said = []
    bot = bots.Bot(1, "127.0.0.1:47270", "Bot1", "", bots.mod_version(), tmp_path, 300.0, said.append)
    try:
        lua.write(f"steam|lanhost|w|Host|{bots.mod_version()}|8")
        host.step()
        bot.start()

        def run(until, seconds=30):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                host.step()
                for line in lua.read():
                    if ">hello|" in line:
                        slot = line[0]
                        lua.write(f"@{slot}|welcome|{bots.mod_version()}||Host|{slot}|8")
                        lua.write(f"@{slot}|sendfile|{world.name}|_klient.sav")
                now = time.monotonic()
                bot.tick(now, 1)
                if until():
                    return True
                time.sleep(0.005)
            return False

        assert run(lambda: bot.state in ("waiting", "loading", "playing")), said
        assert bot.slot == "2"
        assert run(lambda: bot.state == "playing"), said
        assert run(lambda: any(l.startswith("2>ready|") for l in lua.lines)), said
        assert run(lambda: any(l.startswith("2>pname|") and l.endswith("|Bot1") for l in lua.lines)), said
        # Positions start once the host's own position is known.
        lua.write("pos|1.0|1000|2000|300|0||||||0|0|0|G|0")
        assert run(lambda: any(l.startswith("2>pos|") for l in lua.lines)), said
        p = next(l for l in lua.lines if l.startswith("2>pos|")).split("|")
        assert len(p) == 17 and abs(float(p[3]) - 1000) <= 300.1 and float(p[5]) == 300.0
        lua.write("@2|ping|7|8")
        assert run(lambda: any(l.startswith("2>pong|") and l.endswith("|7|8") for l in lua.lines)), said
        lua.write("steam|kick|2")
        assert run(lambda: bot.state == "gone"), said
        assert any("kicked" in s for s in said)
    finally:
        bot.stop()
        bot.kill()
        host.link.sock.close()
        host.lan.close()


def _run_bot(bot, until, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        bot.tick(time.monotonic(), 1)
        if until():
            return True
        time.sleep(0.01)
    return False


def test_bot_leaves_when_the_host_goes_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(bots, "HOST_SILENT", 2.0)
    (tmp_path / "host").mkdir()
    host = coopnet.Bridge(str(tmp_path / "host"), coopnet.UdpLink(0), str(tmp_path / "hs"),
                          lan=lan.LanLink(game_port=47275, listen_port=47276, announce_to=("127.0.0.1", 47277)))
    lua = HostLua(host)
    said = []
    bot = bots.Bot(1, "127.0.0.1:47275", "Bot1", "", bots.mod_version(), tmp_path, 300.0, said.append)
    try:
        lua.write(f"steam|lanhost|w|Host|{bots.mod_version()}|8")
        host.step()
        bot.start()
        end = time.monotonic() + 30
        while bot.state == "joining" and time.monotonic() < end:
            host.step()
            for line in lua.read():
                if ">hello|" in line:
                    lua.write(f"@{line[0]}|welcome|{bots.mod_version()}||Host|{line[0]}|8")
            bot.tick(time.monotonic(), 1)
            time.sleep(0.005)
        assert bot.state == "waiting", said
        # The game closes: no hostbye, its coopnet stops with it.
        host.link.sock.close()
        host.lan.close()
        assert _run_bot(bot, lambda: bot.state == "gone", 10), said
        assert any("nothing from the host" in s for s in said)
    finally:
        bot.stop()
        bot.kill()


def test_bot_gives_up_when_nobody_hosts(tmp_path, monkeypatch):
    monkeypatch.setattr(bots, "JOIN_GIVE_UP", 2.0)
    said = []
    bot = bots.Bot(1, "127.0.0.1:47279", "Bot1", "", bots.mod_version(), tmp_path, 300.0, said.append)
    try:
        bot.start()
        assert _run_bot(bot, lambda: bot.state == "gone", 15), said
        assert any("no welcome" in s for s in said)
    finally:
        bot.stop()
        bot.kill()
