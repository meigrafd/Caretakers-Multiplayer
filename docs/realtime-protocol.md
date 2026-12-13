# Realtime protocol (v2)

Branch `realtime`, started 2026-12-11 from 0.3.28. This describes what is built.
Protocol version 0.5.4-mp8. Tested offline only; the points that need a session
in the game are listed at the end.

## Why

What the three-player sessions of 2026-12-10 showed, and where it came from in 0.3.28:

| Seen | Cause |
|---|---|
| A boat can stand still for up to a second | A receiver tells a restarted stream from late packets only by a 1 s silence (`boat.lua`, `st <= prev.st`) |
| Things disagree for good after one lost or crossed press | Some messages say "toggle", not the resulting state (`sockact`) |
| Waits of 5-30 s before something is put right | Completion is guessed by timers: 160+ timer, radius and delay constants in the scripts |
| Boat, crates, creatures and vehicles drift apart on screen | Each module estimates the other game's clock itself and plays back with its own delay (0.10, 0.12, 0.15, 0.16-0.5 s) |
| The host stutters, more with guests | World scans and catch-up work run in Lua on the game thread |

Measured on those sessions:

- File bridge Lua -> coopnet -> Lua: median 1.1 ms, 99 % under 2.5 ms (600
  lines on an idle machine, Python on both ends; not measured under load).
- Round trip between the games as the mod sees it: 58 ms on average, up to
  1369 ms at worst.
- Host frames over 25 ms: 0.3 % in a session nearly without guests, 2.2 % in
  the longest one with guests.
- Single mod ticks of 100-541 ms on the host (`props` 529, `power` 115,
  `pos` 147, `lobby` 176 on a save). A separate 500 ms frame comes each time the
  pause menu is opened; there the mod's own frame work is 1-4 ms, its cause is open.

- Reading the bridge took the game thread 10 ms or more in 4 of 3030 five-second
  windows; lines waiting to be read were never the slow part.

So the file bridge is not what makes the game feel late. Replacing only the
transport would leave every row of the first table as it is. The message model
and the work on the game thread have to change; the transport follows.

## Streams: where something is now

Boat, players, carried and falling things, creatures, vehicles. Unreliable, the
latest wins. All of them use `rt.lua`; no module has its own ordering or clock.

- **Order** is told by `net.lua`: every line carries a counter, and each game
  counts how often a sender's counter started over (`run`). `rt.newer` compares
  `run`, then `seq`. Time stamps and silence say nothing about order: a restarted
  stream is taken with its first line, a late line is always refused.
- **Clock**: one per sender, shared by all its streams. It follows the line that
  came through quickest and glides (faster when it has to show older poses,
  slower when newer). Nothing has to be agreed between the games.
- **Delay**: 0.16 s, more while that sender's lines come unevenly, at most
  0.5 s. The same for a crate, the boat under it and the player beside it, so they
  are shown at the same moment. Far creatures and vehicles, sent less often, add
  their own interval.
- **Between two lines**: height and tilt of the boat run on a cubic curve through
  the neighbouring poses; x, y and heading on a fitted line, which was 2-3 times
  steadier when the stamps are uneven. When lines stop, the boat runs on for up
  to 0.3 s and then comes to a stop instead of jumping.

## States: what something is now

Switches, machines on/off, cable direction, socket mode, doors, paint, terminals,
levels, box lids. Reliable. The line says the resulting state, never "toggle".

Each carries a version as its last field, `~<number>.<slot>`, added and checked in
`net.lua` alone. The number is one above the highest anyone was heard to use; with
equal numbers the lower slot counts. So all games end with the same word whatever
order the lines come in, without waiting for anything. A game that joins learns the
highest number with its first round trip.

The socket mode is new as a state (`sockst|key|socket|mode`). The old press
(`sockact`) is still sent for a socket whose mode cannot be read after it.

Cables keep their own settling rules: two ends and an owner are more than one value.

## Levels

Within 60 m of a player every round (2 s) as before. Further away every fifth round,
only what changed by 2 % or more or ran empty, reliably. A far line is the host's
word alone and is never used to work out what a guest put in or took. A guest
that comes close hears every level again, also one that ran empty meanwhile. Levels
for a module that is not loaded there wait in the list of things to be set later
(`NP.wish` in `power.lua`) and are set once it is.

## Machine output

A piece made on a boat that another game moves is hidden until that game's copy
appears. It is now shown with the first pose of that copy, falling where it really
falls, instead of once it lies still (1 s in half the cases, up to 15 s). Without any
pose it is shown after 3 s instead of 30.

## Waiting for a lost host

An answer within 3 s of the question coming up is not taken (the next click or key
meant for the game answered it); the question is put again.

## Work on the game thread

- `heap.lua` runs Lua's garbage collector in portions of 1 MB, after a tick or a
  frame, and times it. Left alone it collected 2-4 MB at once in the middle of
  whatever was running.
- Places of loose pieces that lie still are kept for up to 1 s instead of read in every
  pass; the two sea scans no longer run in the same tick.
- `parts.lua` names the slow part inside `props`, `power`, `drops` and `ocean`, and
  writing the bridge and the log file is timed. Ticks over 60 ms are rare (18 in 85
  minutes on the host, the longest 541 ms), hit a different module each time and are not
  explained by the logs of 0.3.28. The next log will say which part it was.

## Transport: files for now

The bridge costs about 1 ms of a round trip of 58 ms, and reading it is not what holds
up the game thread. Replacing only the files would win nothing that can be felt. What
a C++ mod could win is moving costly work (world scans, parsing) off Lua, and later the
network into the game process. Which work is worth it, the part times in the log must
say first.

Whether a C++ mod works here at all is tested by `native/`: shared memory between the
game and a Python process, outside the game 18 us there and back. It uses the Lua
functions UE4SS v4.0.0 exports itself (LuaMadeSimple) and brings no Lua copy of its own,
which is what can freeze the game (UE4SS issue 1476). It ran in the game on 2026-12-11 (solo host, 12 minutes, beside CoopSync 0.3.30): 238,464 lines sent, none lost or changed, calls from a hook worked, and it survived death, the pause menu, a world reload and a normal quit. Not tested: hours of running, other players' machines. When it is built in, the DLL goes into the `CoopSync` mod folder itself, with the files as the fallback; there is no second mod.
The message rules above do not depend on the transport.

## Timers that stay

Only watchdogs (link gone, no pose for 3 s), presentation, and how often something is
looked at.

## To be seen in the game

1. Whether `Port.Type` is the mode the F key switches (socket mode as a state).
2. How boat, players and crates look on uneven lines, above all at full speed.
3. Machine output falling on a moving boat.
4. The lost-host question, when the host quits and when it crashes.
5. Anchors lifting when the lever is pushed on.
6. The `memory:` lines: how long a portion and a full collection take in the game.
7. What the part lines name when a tick takes over 100 ms.
