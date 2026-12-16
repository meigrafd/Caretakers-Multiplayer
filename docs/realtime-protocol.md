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

### Sent less often when nobody is near

`tiers.lua` maps the distance to the nearest other player (from their last `pos`,
no game call) to a rate: under 40 m everything as above. Past that, creatures and
parked vehicles go on every 2nd, 4th or 8th lane run; the own body and a carried
crate every 2nd to 4th interval (0.13 s at most); a driven vehicle on every 4th run
at most; a boat every 0.1 s instead of every tick. Each cap is what its receivers
can take: the 0.16 s playback delay, the 0.3 s after which another stream may take
a crate over, three boat states within 0.6 s, a driver heard of within 1 s. Things
that fall or land are not thinned by distance, nor is a flown drone.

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

### The shared object store

`net.lua` keeps the word that counts for every such object, whichever module it
belongs to: kind and object -> number, slot, the fields after the object as they
stand on the wire, when it was set here. One store, one rule. It also keeps a digest
per kind as the entries change (count and the XOR of a 32-bit FNV-1a hash per entry),
so comparing two games' stores costs no walk.

The store must hold the game's real word at all times, since the next guest's world
is compared with it. So a change is noted also while the host is alone and no line
goes out; and a line for one player (the host's snapshot at a join) that says another
value than the noted one is a change with a new number, not the old word again. A
leaver's state lines waiting at a guest that is still loading are kept (`inbox.lua`):
that guest's store took the word when the line came, so its world must get it too.

What is still outside it: the streams (each has an owner of its own: who holds a
crate, who steers a boat), the cables, the blueprints and who runs a machine. They
move in as they are reworked; a new state kind belongs into `STATE_KEY`.

### Comparing and mending (drift.lua)

Every 10 s the host sends each guest its digests, `sum|<build>|<machines>|<one per
store kind, in net.STATE_KINDS order>`, `-` for a domain that changed in the last
5 s. A guest compares them with its own; three mismatches in a row with both sides
at rest count as drift.

- `heal|*` (guest to host, once its world has settled, every 30 s until answered):
  the store as it stands. Answered per kind with `healset|<kind>|<part>|<parts>|
  <entries>|p`. What the guest has no word on is in the save it loaded: noted with
  its version, not done again. Until this has come a kind is not compared.
- `heal|<domain>` (guest to host, when the domain has drifted; at most 3 times per
  drift, 30 s apart): answered with `healset|<domain>|<part>|<parts>|<entries>`,
  entries as `key=value;key=value` with `%`, `;`, `|`, `=` and line ends written as
  `%XX`, at most 16000 characters a line.
- The guest then goes through the entries. A store kind by the store's rule: the
  host's word, when it is the newer one, is handed to the modules as a line from the
  host; the guest's own word, when it is newer or the host has none, is said again
  with the version it has (it never reached the host). `machines` takes the host's
  owner; an owner only the guest knows is said again without its job, `mclaim|<id>`
  (guest to host): the host takes it when nobody has the machine and tells everyone
  (`mown`), or answers the asker with the owner it has.
- Blueprints (`build`, entries `<key>=1`): what the guest lacks it asks for,
  `bpask|<key>|<key>|...` (guest to host, several lines above 16000 characters), and
  the host answers each key it can describe with `bp` (and `bplook`) to the asker
  only; an unknown key is logged and not answered. Such a `bp` ends with the placer's
  slot, taken only from the host: the copy or ghost belongs to that player. A
  guest's own blueprint the host lacks is announced again; a ghost or copy the host
  lacks is removed; a blueprint from the save is never removed by a repair.

### Joining

`hello` (guest) and `welcome` (host) end with `WIRE_SIG` and the build id
(`lobby.BUILD`, written by `package.py` from the version and every script). The host
answers a guest of another message set with `refused|wire|...` and one of another
build with `refused|build|<release> <build>|<sig>`; nobody is let in with a warning.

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
which is what can freeze the game (UE4SS issue 1476). It ran in the game on 2026-12-11 (solo host, 12 minutes, beside CoopSync 0.3.30): 238,464 lines sent, none lost or changed, calls from a hook worked, and it survived death, the pause menu, a world reload and a normal quit. Not tested: hours of running, other players' machines. Since 0.3.32 it is built in: the DLL is `CoopSync/dlls/main.dll`, the link to coopnet moves to the memory once both sides can, and the files stay the fallback (`native/README.md`); there is no second mod.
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

## The Exodus rocket (rocket.lua)

- `rkhatch|path|index|0/1[|c]`: a fuel hatch (index 1-3) or the door (4) as it is
  now, from any player, through the host to everyone. The receiver runs the game's
  own toggle and keeps quiet about that flag for 3 s; a toggle that does not take is
  set with the timeline setters. Two players crossing: the host sends its own state
  again with `c`, which every game takes.
- `rkst|path|launchState|counting[|bits|s]`: the host's console state, to everyone
  when it changes, to one guest in answer to `rkact`, and as a snapshot (`bits`: the
  four flags as `0`/`1`, last field `s`) to a guest that said `ready`.
- `rkact|path|launch/abort/start`: a guest's console press, to the host only. The
  host makes the same call on its rocket; a guest still apart from the host's state
  after 1.5 s (3 s after its own press) is brought to it, once per host state.
- Modules: an actor with several module components (the rocket's methane, oxygen
  and electricity) keys each one as `<actor key>~<component name>` in `charge`,
  `chargeback`, `mstate` and `mstates`; an actor with one module keeps the plain key.
- `gear|list|layer|pose`: two fields after the list. `layer` is the class path of the
  hand weapon's `EquipmentAnimationBlueprint` (`-` for none), `pose` the
  `EVoyageEquipmentPoseType` number the sender's own linked layer has (`-` unread).
  The receiver links that class into the puppet's mesh and writes `PoseType`,
  `ADSAmount`, `Pitch` and `Yaw` into it after each of its updates; no layer unlinks.
- pos field 16 (flags): `A` while the sender aims down the sights (its weapon layer's
  `ADSAmount` over 0.5); the puppet eases its `ADSAmount` to 1 or 0.
- `shot|sound|n[|m|trigger]`: `m` marks a MetaSound (`AbilityMetaSound`), played as one
  voice per shooter at its puppet's `hand_r`, `trigger` (`-` none) set on it per shot
  and the voice stopped 3 s after the last one. Without `m`, a one-shot sound as before.
- `fx|system|loc|rot[|socket|relLoc|relRot]`: the muzzle flash also relative to the
  bone the weapon hangs on; the receiver attaches it to the shooter's puppet there
  and uses the world place only without those fields or a puppet. Ballistic guns send
  it when their ammunition drops, other guns on a new sound component.

## Vehicles (vehicles.lua)

- `veh` fields 12-14 (gyro only, empty otherwise): 12 the relative rotation `p:y:r` of
  `TiltControlComp`, `PropellerRotatorComp`, `SteeringComp`, `SteeringWheelComp`,
  `PropellerMesh`, `BackPropellerMesh` (`-` for one it lacks; the last two appended);
  13 per spinning part (`PropellerRotatorComp`, `PropellerMesh`, `BackPropellerMesh`)
  `nx:ny:nz:rate`, the local axis and deg/s measured by the sender between two
  following frames (`-` none yet); 14 is sent empty and ignored (it carried
  `PropellerVelocity:CommandedTilt`, the gyro's flight inputs: written into the copy
  they tilted the rotor on top of field 12 and flew the gyro after the driver got
  out). The copy sets its parts every frame (through the DLL) and turns a spinning
  part itself by the rate, taking only its swing (tilt) from the samples.
- `vrest|key|x|y|z|p|y|r`: the host's place of a vehicle at rest. To a guest that
  said `ready` (every vehicle nobody drives, with a `vdur` each), and to everyone
  when one nobody owns came to rest more than 10 cm or 2 degrees from what was
  last told. A guest places its copy unless it moves it, someone drives it, or the
  owner's `veh` lines came within the last 2 s; one not loaded yet waits.
- `vdur` is also sent by the host for a vehicle nobody owns.
- The gyro's anchor is a hook line (`BP_ModuleCable_Hook_C`) from a gyro mooring
  socket with its other end loose; `vehicles.anchorOf(a, b)` names the vehicle for
  `power.lua`.

- `npcfx|key|c|component|1/0`, `npcfx|key|s|id|asset|component|socket|x,y,z|p,y,r`,
  `npcfx|key|x|id` (npcfx.lua): a creature's attack effects, from the game that
  runs it to everyone. `c` switches one of the creature's own Niagara components
  (by name) on the copy; `s` spawns the asset on the copy's component of that name
  at the socket and relative pose (`-` as component: relative to the actor, in the
  world); `x` ends a spawned one.
