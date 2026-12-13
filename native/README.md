# CoopSyncNative (test mod)

A small UE4SS C++ mod that gives Lua a way out of the game process without a
file: two ring buffers of 1 MB in shared memory and an event that wakes the
other side. It is a feasibility test. CoopSync does not use it, the installer
does not contain it, and it calls nothing in the game.

| File | What it is |
|---|---|
| `src/main.cpp` | the mod: `CoopNativeSend`, `CoopNativeRecv`, `CoopNativeTime` |
| `src/ring.hpp`, `ring.py` | the memory, seen from C++ and from Python |
| `src/ue4ss_abi.hpp`, `src/ue4ss.def` | the part of UE4SS v4.0.0 it needs |
| `probe/` | the Lua script and the echo for the test in the game |
| `test/` | the offline test with UE4SS' own Lua layer |

Build (MSVC build tools needed; the installed `UE4SS.dll` is only read):

    py -3 build.py "<game>/Voyage/Binaries/Win64/ue4ss/UE4SS.dll"

Offline test:

    py -3 test/test.py <RE-UE4SS source, tag v4.0.0> <fmt source, tag 11.2.0>

## Test in the game

1. With the game closed, copy `out/CoopSyncNative` into `ue4ss/Mods`.
2. Start `py -3 peer.py` in that folder, then the game. Load a world and play.
3. Stop `peer.py` with Ctrl+C in mid-game and start it again.
4. Read `native.log` in the same folder: one line every 10 s.

Good: every line says `ok` with `wrong 0` (`lost` only around step 3), a line
`call from a hook: ok`, no crash, also when leaving the world and the game.
Remove the folder afterwards.

A new UE4SS version needs a look at `ue4ss_abi.hpp`: the build checks the names,
`test.py` the order of the virtual functions against the UE4SS source.
