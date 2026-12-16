# Stock-take: where the mod changes the host's world

Made 2026-12-14 after saves of an evening loaded broken (boat damaged, cargo
loose, enemies and egg sacks back). The host's world is the one the game saves.
Every place where the mod creates, removes, attaches, holds, hides or writes
something in that world is listed here, with:

- **Kind 1**: a real change to the world. It must happen in the host's game
  through the game's own function, as in singleplayer, so the game saves it.
- **Kind 2**: multiplayer only (puppets, copies, helpers, guests' inventories
  and skills, positions). It must never end up in the save; it belongs in the
  mod's own files or nowhere.
- **Rating**: *real* (the game's own function), *faked* (a lookalike, a hold,
  a hide, a direct field write, a plain `K2_DestroyActor`), or *risky* (a kind 2
  thing that can be saved into the host's world).

The game functions are from the CXXHeaderDump (Voyage.hpp). "Guess" marks what
is not verified.

## The game functions the mod should use

| Job | Game function |
| --- | --- |
| Remove a saved actor | `UVoyagePersistentSubsystem::DestroyActor(Actor, Delay)` |
| Keep an actor out of the save | `UVoyagePersistentSubsystem::SetActorNonPersistent(Actor)` |
| Attach / detach (cargo on the boat) | `UVoyagePersistentSubsystem::AttachActor(Child, Parent, ShowEffect)` / `DetachActor(Child, ShowEffect)` |
| Plug a cable | `UVoyageMiscBlueprintFunctionLibrary::ConnectCable(Cable, From, To)` |
| Unplug / remove a cable | `UVoyageMiscBlueprintFunctionLibrary::DisconnectCable(Cable, bDestroy)`, `DisconnectCableFromSocket(Socket, bDestroy)` |
| Container pose into the save | `ABP_Container_Base_C::PersistTranform()` |
| Egg sack hit | `AVoyageEggSackActor::ApplyDamage(Location, Radius, Damage)` |
| Swarm animal hit | `AVoyageSwarmHandler::DamageParticle` |
| Boat upright | `AVoyageBoatPawn::AddUprightForce(Multiplier)` |
| Free a stuck vehicle | `AVoyageVehiclePawn::AttemptToRelocate(MaxDistance, MaxAttempts, bZeroRotation)` |
| Lift to a floor | `MovingPlatform_C::MoveToIndex` / `MoveToFloor` |
| Terminal style | `AVoyageModuleTerminalActor::ApplyStyle(int32)` |
| World time | `UVoyageMiscBlueprintFunctionLibrary::SetWorldTimeSeconds` |

## Done in 0.3.32

- The game moors the boat (`boat.gameMoors`): no hold, no anchor lifting, no
  hidden damage. `docs/mooring-by-the-game.md`.
- Creatures killed in another game are removed through the persistent
  subsystem's `DestroyActor` (npc.lua `removeActor`), also the sharks near the
  boat at load; every game removes its own living one, the host keeps the list.
- Egg sacks: a full destroy after a burst reaches the host (`DestroyEgg`).
- Puppets and the guests' backpack crates are marked `SetActorNonPersistent`.
  `K2_DestroyComponent` was called with the component instead of its owner
  everywhere but peerinv/peerpower/build; UE refuses that ("May not destroy
  component"), so the puppets kept their save component and streaming source.
  Fixed in peers, gear, drone, lamp and zap.

- All removals of saved actors go through `persist.destroy` (DestroyActor);
  build ghost and chest battery are marked `keepOut`.
- Cables: `ConnectCable` when both ends are known (fallback: the old way);
  an end pulled out of our own real cable is unplugged with
  `DisconnectCableFromSocket`, the cable kept.

- Cargo: `fastenWithoutWeld` and `M.unfasten` go through `AttachActor` /
  `DetachActor` (fallback Unreal's). `weldInto` keeps the game's own
  `WeldPrimitive`.
- Far zones: `pending.lua`, one file per world on the host: items taken
  (`gone`), egg sacks (`swed`), power wishes (`pwish`). Made once the area is
  loaded on the host.
- Boat: a forced take puts the throttle levers to 0 (`SetValue`); tilt uses
  `AddUprightForce` first; "Free the boat" uses `AttemptToRelocate` first.
- Terminals: `ApplyStyle`.
- Speed: per-frame setters and the subsystem lookup through the DLL
  (`native.lua`, `native/src/objects.hpp`).

### Looked at and left, with the reason

- `M.giveId` (fake save id for loose loot without one): the id comes from a
  range the game never hands out, so it cannot meet a real one; the game keeps
  a non-zero id as it is. Moving ids into a Lua table would change every lookup
  by id in props, drops and power for no shown gain.
- Swarm kills by a guest (`KillParticle` on the host): `DamageParticle` would
  drop the loot a second time in the host's world (the guest got it in its
  own); the death XP is already handled. Kept.
- Egg sack hits (`ReceiveAnyDamage`): works (logged "ok"); `ApplyDamage` needs
  a place and radius the message does not carry. Kept.
- Held items with physics off on the host: a save in that moment stores them
  frozen; since 0.3.31 the host replaces such a frozen piece after load
  (`drops.replaceFrozen`). Turning physics on for the save would drop the item
  out of the other player's hand in the host's world.
- `holdAnchors` on a host following a guest's boat: the anchors are saved
  under their spool, where the game keeps a raised anchor anyway; their
  physics state is set by the game at load from `AnchorDropped`.
- Box tags (`Fabricated`, `ExcludeFromModuleGroups`), mooring line fields,
  `Level`/`exp`, `bIsDead`, `PlatformDistance`: no setter in the game; kept.
- Containers in a guest's own zone: kept in that guest's game on purpose (the
  contents move with the guest's game until the host comes); not in pending.

## 1. Most save-damaging, open

### Cargo on the boat (props.lua, build.lua)
- `fastenWithoutWeld` (props.lua ~1589, build.lua fastenOnBoat): physics off,
  a plain `K2_AttachToComponent` to the hull, query-only collision, object type
  22, weld tags. Kind 1, **faked**. The save gets the tags and pose but probably
  no AttachParent (the subsystem never heard of the attach, guess). Most likely
  cause of the "exploded" containers. Use `AttachActor`.
- `weldInto` (~1435): `WeldPrimitive` plus hull physics toggled, then
  `setWelded` writes object type 22 (the game keeps 5). Partly real. Use
  `AttachActor`.
- `reweld` (~1894) fights the game's own detach; `M.unfasten` (~1573) uses
  `K2_DetachFromComponent`. Use `DetachActor` / leave it to the game.
- Held items (props.lua ~2571, ~1633 handOver, ~3454): physics and collision
  off on the host's real item while another game drives the boat. **Risky**:
  the code itself notes items saved that way (~2263). The host should simulate
  what it saves.
- `refreshBoxes` (~2071) adds tags `Fabricated` and `ExcludeFromModuleGroups`
  to every player box; tags are saved.
- `M.giveId` (~2241) writes a made-up `PersistentUniqueId` into the item's save
  component. **Risky**: the fake id goes into the save. Keep it in a Lua table.

### Cables (power.lua, peerpower.lua)
- `applyCable` (~2452-2485): cable ends teleported onto the sockets and
  `TryEstablishConnection(40)` (by proximity; 8 of 35 copies plugged in a test);
  as a fallback `EstablishConnection` socket to socket with the cable only drawn.
  **Faked**: the cable is saved unplugged or half plugged. Use `ConnectCable`.
- "oneEndIn" (~2402): the host destroys its real cable and spawns a new one
  with one end in; if the spawn fails the cable is gone from the save. Use
  `DisconnectCableFromSocket(socket, false)` on the real cable.
- Many `K2_DestroyActor` on cables (~776, 781, 2155, 2187, 2417, 2432, 2508,
  2687, 2951, 3366, 3730). Use `DisconnectCable(cable, true)`.
- `spawnCopy` falls back to console `summon` (save id 0): such a cable is not
  saved. Never on the host.
- Field writes: `MaxLength`, `bCanSnapFromStretching`, `ItemsConsumed`,
  `CableItem`, `bIntegratedCable` on the host's real mooring lines,
  `CableLength` every 0.5 s on mooring copies (the game saves segments, not the
  length). No setters found; `AddSegments` for the length.
- Puppet chest battery (peerpower.lua makeBody): a runtime-spawned battery whose
  save component goes only after 3 s. **Risky**; cables plugged into it are saved
  with one end in a battery that is not saved. Mark it `SetActorNonPersistent`;
  unplug body cables before a save.
- Wishes for areas the host has not loaded live only in memory (NP.wish):
  lost when the host quits. Need a mod file or the area loaded.

### Boat followed on the host (boat.lua)
- `holdAnchors` (~254, every frame while following): anchors physics off and
  teleported under the spool, also while reported dropped. **Risky** if the host
  saves while a guest drives.
- `own.forcedTake` / `own.pin` (~2694, ~2709): after a silent owner, leftover
  throttle pins the boat (hull physics off, held pose) with no end. **Risky**.
  Zero the throttle through the lever (`SetValue`) instead of pinning.
- `limitTilt` (~1805) teleports upright: use `AddUprightForce`. `M.unstuck`
  (~1629): use `AttemptToRelocate`.
- A guest's boat far away is streamed on the host only near a boat it took;
  gyro and skimmer never. The host saves where it last saw them.

### Vehicles (vehicles.lua)
- Copies keep physics off and `IsPossessed` / interaction off while another
  player sits in them (`setPhysics`, `markTaken`). **Risky** if saved (guess).

### Removal and building
- `K2_DestroyActor` on saved actors: props `handleGone` (~2830), `goneByPlace`
  (~2736, ~2750), `M.claimed` (~3091); build `destroyLocal` (~225); drops
  `replaceFrozen` (~830, guess: the old piece comes back next to the new one).
  Use `DestroyActor` (or the game's own dismantle / recycle in the game that does
  it).
- `buildRemote` (build.lua ~560): the host destroys its real blueprint and
  summons/spawns the module, raw attach, physics off. Let the host's real
  blueprint finish (`AttachSpawnedActor`) or spawn plus `AttachActor`.
- Build ghost fallback (build.lua ~417): summoned module whose save component
  may stay. Mark it `SetActorNonPersistent`.

### Containers (boxes.lua)
- `InitialLootSpawned = true` written directly (~778, ~825); lid `IsClosed`
  written before `Open`/`Close`. Changes in a guest's own zone are kept in that
  guest's game only (~418, ~739): the host's save keeps the old contents.

## 2. A guest's own zone and the host's save

What a guest does far from the host reaches the host's world only if the host
has that area loaded at that moment:
- picked-up loot (`gone`: "not found here", dropped after 120 s): the item is back
  after load and in the guest's inventory too;
- egg sacks (`swed` is dropped when the sack is not loaded on the host);
- container contents (kept in the guest's game on purpose);
- cable / power changes (in-memory wishes);
- welds and rests (kept 30 s);
- builds (spawned at a world position, possibly in unloaded space);
- creatures: covered since 0.3.32 by the host's `npcDead` list.

The general fix is one mechanism instead of one per module: the host keeps every
world change it could not apply (by save id) in a mod file per world, and applies
it through the game's function when the actor is loaded, as `npcDead` does.

## 3. Other kind 1 places, minor

- swarms: `KillParticle` for a guest's kill (no loot, no death): use
  `DamageParticle`. `ReceiveAnyDamage` on an egg sack: use `ApplyDamage`.
- ocean.lua `zoneAreas`: `MaxToSpawnActive = 0` written on trash areas in far
  zones (probably not saved).
- prog.lua: `Level`, `exp`, `LevelCapExp` written directly (saved). death.lua
  `bIsDead = false` (saved). No setters found.
- doors.lua `liftPlace`: `PlatformDistance` written, the saved target is not.
- terminals.lua: `StyleIndex` written: use `ApplyStyle`.
- machines.lua `mirrorQueue`: lends materials and writes the counts back; a
  partial restore duplicates or loses items.
- npc.lua `SetCurrentTarget(puppet)`: a puppet reference in NPC AI data (guess
  whether saved).

## 4. Real already (no change)

Switches (`ToggleSwitch`), sockets (`SocketInteractAction`), module states
(`SetDesiredModuleState`), levels (`AddResource` & co.), doors (`SetDoorState`),
ladders (`Extend`), repair, paint, mooring line freed (`BreakConnection`),
boat levers (`SetValue`), anchors (`DropAnchor`/`LiftAnchor`), map icons, quests
(`CompleteQuest`), NPC hits (`DoDamage`), egg sack `DestroyEgg`, swarm
`SpawnParticle`, durability (`ApplyDamage`/`Repair`), XP and skills
(`GainExp`, `AddSkill`, `AddEnhancer`).

## 5. Guest worlds

A guest saves its copy of the host's world and can host it later (`ownOrigin`).
Everything the mod fakes on a guest (summoned NPC copies, hidden own NPCs,
stopped spawners, puppets, crates) is then in a world someone hosts. Mark copies
`SetActorNonPersistent`, or do not offer guest copies as host worlds.

## Order of work

1. Cargo on the boat through `AttachActor` / `DetachActor`; the host simulates
   what it saves.
2. Cables through `ConnectCable` / `DisconnectCable`; no destroy and respawn.
3. All removals through `DestroyActor`.
4. One "pending world changes" file on the host for areas it has not loaded.
5. Boat follower: anchors and forced pin.
6. The minor field writes.

Each step on its own, tried in the game before the next.
