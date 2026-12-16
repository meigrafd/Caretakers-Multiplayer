# Mooring by the game, not by the mod

Status: steps 1 and 2 built (0.3.32, `boat.gameMoors`), not yet tried in the game.

## What went wrong (2026-12-13)

The host plugged both mooring lines himself at 22:18-22:19 (host log: real
`BP_ModuleCable_Mooring_C`, socket male on the barge to socket female on the
quay). From then on the mod did the mooring, not the game (`boat.lua`):

- **Held the boat.** Hull physics off, the mod pulled the boat toward the quay
  ends of the lines at 50 cm/s (the game's own lines reel 14 cm/s) and then
  locked it (`CFG.PULL_SPEED`, `TWO_LINE_SECONDS`, `LOCK_STILL`).
- **Fought the anchor.** "anchors up (moored)" every 2 s, the game dropped it
  again at once, "anchor drops again after each lift, left for 120 s", the
  whole evening.
- **Hid damage.** "protected from damage while mooring (health 9955)": the
  hull's health was set back with `OverrideHealth` after every hit counted as a
  knock.

The game saved its own state of these things, not the mod's:

- The saves of that evening load with the boat **not moored**, the lines off
  their sockets or lying beside them (user, singleplayer without the mod). A
  line the mod pulled further than the game reeled it is overstretched in the
  save; the game's physics runs on load and the line comes off
  (`AModulesConnectCable::bCanSnapFromStretching`, `CableSnapLength`).
- In singleplayer the moored boat rides the waves (the game's lines hold it on
  physics); in co-op it lay still (held by the mod).
- 22:52 save: thunderstorm, the barge drifting free, a sea mine beside it.
  23:02 save: the barge broken, deck tanks gone. In play nobody saw damage: the
  guard kept the health up.
- The deck tanks themselves are saved correctly (`docs/guest-inventory-in-save.md`
  tool, 2026-12-14): same place, same attachment, same bytes as in a good save.

## The game's mooring

`AModulesConnectCable` with `bMooringCable`: a physics cable between
`BP_MooringCable_Socket_Male_C` (on the barge) and `..._Female_C` (on the
quay). It pulls the hull with `CableStretchForceMultiplier` /
`CableStretchForceOffset` and reels in (`StartCableReelIn`,
`OnCableReelIn`). It needs the hull to simulate physics. Its connection is
saved with the cable (`ModuleIDA/B`, `SocketIDA/B`, `bDisconnectedA/B`).

## The change

1. **The game that moves the boat (host or guest) moors by the game.** The
   zones let a guest sail the boat, the skimmer or the gyro without the host
   (user 2026-12-14), so this is the owner, not the host. While a line is in,
   the hull keeps its physics; no pull, no lock, no height hold (`M.native`
   for the owner). No anchor lifting because of mooring. No damage guard: what
   hits the boat counts, as in singleplayer.
2. **The other games follow the owner's boat**, as for a boat under way (hull
   physics off on followers, as today). Their lines are copies that only
   show; they never pull. The host's world, the one that is saved, then has
   the boat where the owner's game moored it and the line copies plugged.
3. **A player plugs or unplugs a line:** that game takes the boat
   (`boat.claim`, as before) and so moors it by its own game; the others get
   the line by the cable sync (`TryEstablishConnection`).
4. **Taking the wheel** at the moored boat: the owner moves as before; the
   game's lines hold or snap as in singleplayer.

## Risks, from earlier tests

- 2026-11-19: with the height held and the lines left to the game, the hull
  was pressed into the quay and thrown out. That was the mod holding the
  height; here the mod holds nothing.
- 2026-11-18: in co-op the moored boat rode the waves for the guest (the
  user wanted it still). With 2 the guest shows the host's boat, which rides
  the waves as much as in singleplayer.
- The bench mode for this exists (`M.native`, `kajmatning.lua`) but was never
  tried with players. First test: host alone, moor, save, load in
  singleplayer: moored, lines in. Then with a guest.

## Steps

1. Done: `boat.gameMoors` (on). The owner does not hold, pull or lock a moored
   boat, a take-over at the quay does not hold it, no anchor lift because of
   lines, no damage guard. Off, the old hold is back (its tests run with it
   off). `luatests/test_boat_game_moors.py`.
2. Plugging a line: whoever handles a line takes the boat (`boat.claim`,
   as before), so the plugging game is the owner and its game moors. The
   others get the line by the cable sync. The mooring lines are built into
   the barge ("mooring line made built-in"); on 2026-12-13 no mooring line
   failed to connect in the host log, so no `CableItem` fallback was added.
3. Test as above. Then remove the pull and lock code.
