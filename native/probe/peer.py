"""Echo for the probe: sends everything the game writes straight back.

Start it before or during the game, stop it with Ctrl+C. Stopping and starting
it again in mid-game is part of the test.
"""
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent)]
from ring import Bridge  # noqa: E402


def main(seconds=None):
    bridge, starts, total, shown = Bridge(), None, 0, time.monotonic()
    end = seconds and time.monotonic() + seconds
    print("Waiting for the game ...", flush=True)
    try:
        while not end or time.monotonic() < end:
            bridge.wait(200)
            if bridge.ready and bridge.starts != starts:
                starts = bridge.starts
                print(f"Game connected (start {starts})", flush=True)
            data = bridge.from_game.read()
            while data and not bridge.to_game.write(data):
                time.sleep(0.001)
            total += len(data)
            if time.monotonic() - shown > 10:
                shown = time.monotonic()
                print(f"{total / 1024:.0f} KB echoed", flush=True)
    except KeyboardInterrupt:
        pass
    bridge.close()


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else None)
