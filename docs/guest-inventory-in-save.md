# A guest's own inventory, put into the world before it loads

Status: design, nothing built yet (2026-12-14).

## Why

Today (`inv.lua`) a guest loads the host's world, which holds the host's
character with the host's things. Only after the load the mod empties that
character and puts the guest's own things back from a file, item by item.
Players see it (user 2026-12-13):

- a long list of "new" items and quests each join,
- for some seconds the host's things,
- the vault is not kept at all: equipment kept there was missing,
- every put-back that fails loses the item for good.

Goal: the guest starts with its own things, put in by the game itself while it
loads, the way the game loads a singleplayer save. The mod changes nothing in
the world after the load.

## What the save holds (CXXHeaderDump, Voyage on UE 5.8)

```
UVoyageSaveGame
  0x40 TMap<FString, FGameProgress> GameProgress
FGameProgress (0x6A0)
  0x000 FPersistentPlayerData PlayerData       level, exp, location (no items)
  0x138 TMap<int32, FVoyageItemSerialize> ActionBar
  0x188 TSet<FPrimaryAssetId> Skills
  0x228 TMap<FName, FPersistentWorldActorList> PersistentActors
  0x408 TMap<FPrimaryAssetId, FVoyageEnhancerData> Enhancers
FPersistentWorldActorList
  0x00 TMap<uint64, FPersistentWorldActor> actors
FPersistentWorldActor (0x2B0)
  0x000 uint64 persistentId
  0x0B8 TSoftObjectPtr<AActor> Owner
  0x0E0 FVoyagePackedTransform Transform
  0x1F8 TMap<uint32, FPersistentWorldComponentData> ComponentData
  0x298 TArray<uint8> ByteData
FPersistentWorldComponentData
  0x00 TArray<uint8> ByteData
```

The inventories (backpack, vault, holster, worn equipment, paint) are not a
list of their own: they are byte blobs the game wrote into the
`ComponentData` of the player character's record in `PersistentActors`. The
player character has the same save id in every game that loads one world
(`props.lua`, `onPlayerBody`).

## The idea

No bytes made by the mod: only records the game itself wrote are moved.

1. **The guest's own save.** When a guest leaves or the world is saved, its
   game also writes a private save of the world (`RequestSaveGame` into a
   slot of the mod's, outside `Coop/`). Its character record holds the
   guest's things, packed by the game.
2. **Before the load.** `lobby.lua` already loads the host's world into a save
   object (`LoadGameFromSlot`) and then travels with it
   (`TravelToWorldWithSaveGame`). Between the two it loads the guest's
   private save as a second object and calls the DLL with both addresses.
3. **The DLL** finds the player character's record in both, and for each
   component key present in both swaps the two `TArray<uint8>` headers
   (pointer, count, capacity). Swapping needs no memory of its own: each blob
   stays allocated by the game and is freed by it with its new owner. No key
   is added or removed, so no hash is rebuilt. The `ActionBar` is swapped the
   same way. The position (`Transform`) stays the host's.
4. The game loads the world with the guest's things in it.

## Open questions, to answer before code

1. **Which component keys are the inventories.** The keys are `uint32`
   (probably a hash of the component name). A read-only dump of a real save
   answers it: keys and blob sizes of the character record, compared between
   two saves with different things carried.
2. **Equipped items are actors of their own.** A worn weapon or lamp is a
   separate record (`Owner` = the character). The host's worn weapons would
   stay in the world and the guest's would be missing. Either those records are
   swapped too (same need: find them by `Owner`), or worn items are kept
   unworn in the backpack and put on after the load (today's `equipTick`).
3. **The first join**, with no private save yet: today's start kit path stays.
4. **Version.** A private save from an older game build: skipped when its
   `Version` / `GameBuildLastUpdate` differs from the host's.
5. **What else is the player's.** Battery and health (`#body` today), skills,
   enhancers: likely in the same record or in `GameProgress`; decided after the
   dump.

## Steps

1. **Read-only dump** (DLL, offline built, run once in the game on request):
   load two saves into objects with `LoadGameFromSlot` (no travel), print for
   the player character the component keys and blob sizes, and the records
   whose `Owner` is the character. Nothing is written.
2. **Offline test** of the TMap walk and the swap in C++, on fake objects laid
   out as above (`native/test`), including empty maps, a missing character, a
   key only on one side.
3. **The swap in the game**, behind a host setting, with today's restore as
   the fallback when the DLL is missing or the swap says no.
4. **Remove the put-back** in `inv.lua` once the swap has held for a session.

Each step is tried in the game only after asking; a crash in the swap would
land in the load, so step 3 first runs on a copy of the world.

## Risks

- A wrong offset reads or swaps the wrong memory and crashes the game. The
  layout is checked at run time: the DLL reads the `UVoyageSaveGame` class's
  property offsets through the reflection data (`FProperty::Offset_Internal`)
  instead of trusting the numbers above, and refuses when they differ.
- TMap layout (`TSparseArray` + hash) is the engine's; read only, never
  written, except the three words of a `TArray` inside a value.
