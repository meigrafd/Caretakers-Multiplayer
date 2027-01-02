# CoopSync's DLL

A small UE4SS C++ part of the CoopSync mod itself (`CoopSync/dlls/main.dll`
next to `Scripts`; UE4SS loads both from the one folder). It gives `net.lua` a
link to coopnet in shared memory instead of the files `out.log` / `in.log`:
two ring buffers of 1 MB and an event that wakes coopnet when the game wrote.
It starts no thread. `src/objects.hpp` calls the game, only inside a Lua call on Lua's
thread: weak handles for the Lua mod's objects (`CoopNativeHold` & co.), a kept
`FindFirstOf`, and the per-frame setters (`CoopNativeSet`), with the setters'
parameters read by name from the game's own functions.

How the two sides move over (`src/ring.hpp`, `mod/CoopSync/Scripts/net.lua`,
`coopnet/ring.py`): the mod makes the memory and writes its name to
`io/<role>/ring`; coopnet opens it. Each way starts on its file; its writer moves
to the memory once its reader has said it reads there, with `ring|0|on` as its
last file line, and its reader follows after that line. Without the DLL, or with
a coopnet that does not know the memory, both ways stay on the files.

| File | What it is |
|---|---|
| `src/main.cpp` | the DLL: `CoopNativeOpen`, `Send`, `Recv`, `Peer`, `Writes`, `Time` |
| `src/objects.hpp` | handles (an object the game unloaded and renamed to a GUID is gone for them), `CoopNativeFirst`, `CoopNativeSet`, `CoopNativeFind` (`mod/.../native.lua`). What the engine is still loading is left out by its internal flags (the whole package's, they stay until it is done): `CoopNativeFind` answers nil, true for it, nil alone for what is not there |
| `src/live.hpp` | the engine's create and delete listeners: per watched class what was made and destroyed, in order (`CoopNativeTrack`, `CoopNativeEvents`; `native.all` in Lua) |
| `src/fields.hpp` | which objects of a class are new or changed in the fields named, compared in memory each tick (`native.fields`; the cables' plugs, lengths and directions, `power.lua`); one byte inside a structure of an object (`native.fieldByte`; a socket's direction, `mounted.lua`) |
| `src/hooks.hpp` | UE4SS' hooks on the game's calls: an actor's end with its reason and callers, functions as they are called, also with the object they were given, a recorder (`native.watchEnd`, `native.onCall`, `native.onCallArg`) |
| `src/spawn.hpp` | an actor made in one step: the game's deferred spawn with settings in before it begins play (`native.spawn`) |
| `src/persist.hpp` | a placed thing as the game's own save record and made from it in another game: `GetPersistentData`, `GetPersistentDataAsByteArray`, `GetPersistentDataFromByteArray`, `SpawnRuntimeActorFromData`, `RestoreActorState` (`CoopNativeSaveBytes`, `SpawnBytes`, `RestoreBytes`; `placed.lua`), and whether the loaded world has a thing, loaded right now or not (`CoopNativeSaveHas`; it needs the names of the save components, which `CoopNativeSaveNames` learns from what is loaded) and where that record has it (`CoopNativeSavePlace`) |
| `src/save_ids.hpp` | the number the game's save records are kept under (`PersistentUniqueIdRuntime`) from the one a thing is known by (`PersistentUniqueId`): their difference is a hash of the component's, the thing's and the world's names |
| `src/settings.hpp` | the saved settings of signal modules and every other saved field of a watched actor, compared in memory: which ones a player changed (`native.settings` in Lua, used by `sigsync.lua`) |
| `src/proptext.hpp` | a saved value of the game as text and back by the game's own conversion (`ExportText`, `ImportText`), whole structs and maps: read, written, given to a function, compared in memory (`CoopNativeTextGet`, `TextSet`, `TextCall`, `TextWatch`, `TextChanged`, `TextDrop`) |
| `src/gate.hpp` | one native function of the game held for single objects: while it runs for one of them, a bool of another object reads true, which the function itself takes as "do nothing" (a pod's `FeedHuman` and its rack's `bPaused`); and a float set to 0 inside the call that destroys an actor (a pod's `GrowTimer` and its seed). `native.gate` in Lua, used by `growth.lua` (`CoopNativeGate`, `Ward`, `GateClear`, `GateTold`) |
| `src/sea.hpp` | the clock the sea runs by, for the same waves in every game (`native.seaClock` in Lua, used by `waves.lua`): the float behind Unreal's `r.Water.OverrideWavesTime`, which the released game locks for its console. Found by that name in the game's own program, no address is written down; not found, the sea stays each game's own. Without a word for 3 s the game's own clock runs again (`CoopNativeSeaClock`) |
| `src/created.hpp` | the engine's new-object listener: the newest objects of one class (`CoopNativeWatchNew`, `CoopNativeNewSince`) |
| `src/ring.hpp` | the memory; `coopnet/ring.py` is the same seen from coopnet |
| `src/ue4ss_abi.hpp`, `src/ue4ss.def` | the part of UE4SS v4.0.0 it needs |
| `test/` | the offline test with UE4SS' own Lua layer |

Build (MSVC build tools needed; `package.py` does it for every release, against
the UE4SS it ships):

    py -3 build.py "<game>/Voyage/Binaries/Win64/ue4ss/UE4SS.dll" [<copy to>]

Offline test (builds a stand-in UE4SS.dll from the sources, then the DLL):

    py -3 test/test.py <RE-UE4SS source, tag v4.0.0> <fmt source, tag 11.2.0>

It checks the order of UE4SS' virtual functions, the edges of the ring (bad
names, every offset, a message of the full size, a full ring), and the real
`net.lua` against the real coopnet `Bridge`: 3000 lines there and back, first
on the files, then in the memory, none lost or out of order.

A new UE4SS version needs a look at `ue4ss_abi.hpp`: the build checks the names,
`test.py` the order of the virtual functions against the UE4SS source.
