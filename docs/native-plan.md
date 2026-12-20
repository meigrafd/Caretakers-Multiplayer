# The C++ part: plan

What may move from Lua to C++, in which order, and how each step is checked.
The rule (2026-12-11): one mod only. The DLL lives in CoopSync itself
(`CoopSync/dlls/main.dll` next to `Scripts`); no second mod for players. Only
work a log has shown to be slow or unsafe moves; the Lua path stays as the
fallback until the C++ one has held in the game.

## Why

Measured in play (0.3.31, 2026-12-12/13):

| Where | What | Cost |
|---|---|---|
| Lua <-> coopnet | append-only files `out.log` / `in.log`, read by polling | a frame or more per line each way, file I/O every tick |
| Every UE call from Lua | the UE4SS Lua layer | 20-75 us a call; a frame of puppets, NPC copies and the boat is hundreds |
| Lookup by path | `StaticFindObject` while the world streams in | 20-25 ms a call (crates, charging, machine states: up to 300 ms a second) |
| Copies of other players' things | spawned, then fixed up in Lua | a window with the wrong state: the boat ran into a copy without physics |
| Handles kept in Lua | an object the game destroys meanwhile | the guest crash on a summoned angel (moved in the frame it was destroyed) |

What C++ does not change: each player has a world of their own, and the mod
rebuilds every thing in every world. Game systems the mod does not know yet
(the human pod, the growth rack) stay work of their own.

## Steps

Each step: a measure in the log before and after, offline tests, one session
in the game with two players, then the next.

1. **Link to coopnet in shared memory.** Done in 0.3.32, tested offline (the
   real DLL, `net.lua` and coopnet: 3000 lines, files then memory, none lost),
   not yet in the game. The ring replaces `out.log` / `in.log` once both sides
   can; `net.lua` keeps the file link when the DLL is missing, and coopnet when
   the mod names no memory. The DLL is `CoopSync/dlls/main.dll`; `package.py`
   builds it and the installer ships it. Gain: no file I/O per line or tick,
   coopnet wakes as soon as the game wrote (29 us there and back offline).

2. **Handles that cannot go stale.** Started in 0.3.32 (`objects.hpp`,
   `native.lua`): weak handles by address, a kept `FindFirstOf`; with the
   UE4SS exports (`FWeakObjectPtr`, `ProcessEvent`, the reflection of a
   function's parameters), not a second build of UE4SS. Lookups by path still
   go through Lua. A C++ table of weak object pointers by
   save id and by path, filled from BeginPlay and EndPlay. Lua asks by id or
   handle and gets nil for a dead object instead of a freed one. Lookups by
   path in the polls (crates, power, props) go through it. Gain: no stale
   handle crashes, no 20 ms lookups at sea.

   First part of the table in 0.3.32 (`created.hpp`): the engine's own
   new-object listener (`FUObjectArray::AddUObjectCreateListener`) tells the
   DLL of every object made; it keeps the newest of one watched class, and
   Lua asks for those made since a mark. Used for the muzzle flash, which was
   a walk over every Niagara component (60-110 ms in one frame). Then
   `live.hpp`: up to 256 watched classes (32 until 0.3.35, fewer than the
   mod asks for) and their subclasses, matched by the FName index of the
   class name as FindObjects matches names, with a delete
   listener as well; Lua keeps a list per class (`native.all`) and applies
   only what was made and destroyed since it last asked. The polls that asked
   FindObjects / FindAllOf for a whole class every few seconds (boxes,
   machines, npc, power, repair, props, drops, ocean, boat, vehicles, peerinv,
   peerpower, inv, death, peers, loading, swarms) use it; one-off lookups
   (menus, settings, a class known only at run time) stay as they were.
   Cost in the listener: a class chain walk per object made (no lock unless
   it is watched), a lock and a map lookup per object destroyed.

3. **Spawn in one step.** Copies (drops, machine output, NPC copies, cables)
   are spawned deferred: attached, collision and physics set before they
   begin play. The window the boat ran into is gone.

   First part in 0.3.32 (`spawn.hpp`, `native.spawn`): the game's own deferred
   spawn (`BeginDeferredActorSpawnFromClass`, `FinishSpawningActor`), their
   parameter blocks read by name, with bytes and floats of the new actor set
   in between. Used for the copies of the host's creatures (`npc.makeCopy`):
   at the creature's place, life span off. Drops, machine output and cables
   still spawn from Lua.

4. **Placing in the frame.** First part in 0.3.32: the setters themselves run
   in the DLL (`CoopNativeSet`), one Lua-to-C call each (0.25 us offline)
   instead of the Lua layer's 20-75 us; the interpolation stays in Lua. Puppets, NPC copies and the followed boat are
   placed by C++ from the received poses (the interpolation of `rt.lua`),
   in the right tick group, without a Lua call per actor.

5. **Events instead of looking again.** Started in 0.3.32 (`hooks.hpp`):
   the DLL is in UE4SS' hooks on ProcessEvent, on script-to-script calls and
   on EndPlay (the overloads that can be taken out again when the DLL is
   unloaded). Measured in the native test: 10 ns a call with functions
   hooked, 13 ns with the running calls kept per thread.
   - An actor's end, as it happens, with the engine's reason, the script
     calls it happened in and the native callers (`native.watchEnd`). Used
     for the creature copies, which the mod lost without knowing why.
   - Any function of the game after it returned (`native.onCall`): the
     module is told at the next tick and reads the object's state then.
   - A journal (`CoopNativeJournalOn`, `CoopNativeJournal`): every call
     counted per function, the calls of functions called seldom kept with
     their time and object; `gameev.lua` writes them to the log (debug).
   - A recorder (`CoopNativeRecord`, `CoopNativeRecorded`): the functions
     called while something is done in the game, the rare ones by name.
   Next: one session with the recorder per system (switches, doors,
   machines, inventory, equipment) to learn which function each change
   calls; then that system's poll becomes a rare safeguard. Functions the
   game calls from C++ without ProcessEvent are not heard this way: those
   systems keep their poll.

   Lookups by path (step 2) go through the DLL as well since 0.3.32
   (`CoopNativeFind`): the engine's hash tables as UE4SS reads them, checked
   against the game's own lookup while in use (`native.FAST`).

6. **Network in the game.** Steam networking from the DLL; coopnet.exe is
   no longer needed for play (it may stay for the menu, updates and reports
   until those move too).

Steps 2 to 5 call into the game. That needs the UE4SS C++ API (RE-UE4SS
v4.0.0 headers and its Unreal module), not only the small ABI `native/` uses
now: the build setup grows, and every UE4SS update needs a check.

## Not moved

Game logic that waits on the game (a pod taking its seed, a rack its pod),
decisions about who owns what, and the menus stay in Lua. Moving them would
make them faster to run but not more correct.
