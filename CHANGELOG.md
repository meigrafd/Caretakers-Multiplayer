# Changelog

## 0.3.35 — signal module settings, mounted cables at the guests, guests keep their things per world, whale

Network protocol 0.5.8-mp8: all players need this build (sigset, sensv and questtrig are new, worldname carries the world's id).

- New: what a player sets in a signal module's screen (a chip's program, processors, sequencers, switches, actuators, sensors, logic gates) is set in every game (user 2026-12-17: "Level > 0.35" set in a chip at the host, the guests' chip kept its old program). Not picked by hand: the module's saved properties were read out whole for every kind there was, and all of them go over but the ones that hold what the module is doing right now (a chip's running values, a processor's timer and held value, a sequencer's step), which each game works out for itself from the same inputs. The game writes the module's record anew for this, as it is at that moment; the first try took the record of the last save, in which a changed program was not yet, so nothing went over (user 2026-12-17, 21:23). The other games read the settings in with the game's own reader; a chip then runs its new program. The electricity actuator, missed by the first list of kinds, now comes along, and so will kinds a later update adds to the same families. Looked at each second for the modules within 8 m of a player. The debug log names the properties that changed with each send, and every 10 s how long writing a record took. A module a chip names by its address is the same in every game for modules from the save; for one built in this session it may not be.
- New: sensor readings come from the host (user 2026-12-17, 21:23: the wind sensor's value differed). Each game measured for itself once a second, from its own wind and its own copy of the boat, and every chip, display and valve fed by a sensor followed its own value. The host now sends its sensors' readings that changed (four times a second at most), and the guests put them into their sensors and out on their sockets as the sensor does; their own sampling is overwritten in the next tick. A sensor out of the host's area measures for itself, as before. The debug log says every 10 s how often a guest's game had measured its own value in between.
- Fix: a data cable a guest laid between two sensors was gone again a moment later, in every game (user 2026-12-17, 21:22). The host's copy could not be plugged by the game (the two sockets 81 cm apart) and went out as unplugged by the host; the guest's game then took the cable away. A copy no longer sends plugs it could not take, and its ends now hang on the sockets as a plugged end does, instead of floating off.
- Fix: with skills kept per player, an item one player scanned was not unlocked for the others (user 2026-12-18: a mission asks to scan parts; a guest scanned the electro triode, the others had to scan it again). In that mode nothing new in the build menu was shared, scans included, though a scan costs no skill points. Now only the items a skill gives stay each player's own; whatever no skill gives (a scanned item) goes to everyone again, as with shared skills.
- Fix: decorations and other items made from a blueprint stood somewhere else for the other players, or were missing (user 2026-12-18: a small table, a wall stair). The placer's game sent such an item twice, as its drop and as what the blueprint became, with the same id, and the others made two pieces in one spot that shoved each other away: read live at the host, the table lay 108 m lower under water and its second piece was gone. Whichever of the two lines comes first now makes the piece, the other makes none. A player who then took away the piece where they saw it took away the real one, which is right once all see it in one place.
- Fix: a blueprint removed before it was built could be sent as built into a lamp or tool a player carries (user 2026-12-18: a wall stair's blueprint "built into" the host's headlamp). Carried equipment and anything hanging on a character is never taken for a blueprint's result.
- Fix: storm volumes went round and round between the games since 0.3.34, and a guest stood in storms stacked on him at the host (user 2026-12-17: "my friend explodes for me but walks on normally"). The new sync of placed things (placed.lua) took each game's mirror of the host's storm volumes for something new, every other game made it again and sent its own copy back: 853 such lines in one evening, all of them weather volumes. Storm volumes (VoyageWeatherVolume) are now left to the weather sync, which already mirrors the host's.
- Fix: a gate the host could not open for lack of power stood wide open for the guests (user 2026-12-17). Switched on without power, the gate wants open and stays shut (read live: BP_WarehouseDoor_C, wanted state opening, standing, position 0); the guests took the "open" and, since the gate had no power there either, put it at its open end by force, a rule from upstream meant for doors without a motor. Every door that has a motor (a module and power use, all of the game's doors read live, the hand-pushed ones too) now only gets the state, and does with it what that game's power allows; a hand's positions are sent as before. Only a door without any motor is still put at its end.
- Fix: the game crashed twice in the mod's tick (user 2026-12-18, access violation in UE4SS' property lookup on a freed object). The new quest-trigger sharing (below) kept the triggers it found for a minute and read their flags every 3 s; one the game unloaded in between (the boat sailing on, a save) was read anyway, and no error catch helps there. The triggers are no longer looked at at all: the DLL tells of each call of a trigger's own functions (its load, its check) and hands the actor out only while it lives, so the mod reads a trigger only inside that moment and keeps none. A trigger from another player is looked for when the message comes and set at once, or set when the DLL tells that it loaded here. Also: the mirroring of a creature's anim variables now picks them by the variable's own type and reads only bools and numbers (vectors and rotations such as the laser shark's aim are left out until a solo test), and the module census asks a module nothing before it knows the module and its owner are still there. Not yet tried in the game.
- Fix: game objects the mod kept from one tick or frame to the next were asked IsValid later, and on an object the game had freed meanwhile (a cell streamed out while sailing, a save, something picked up, dismantled or killed) that read is an access violation past every error catch: the pattern of the two crashes above, found in some 30 places by a sweep of all modules. The busiest are now held through the DLL as weak pointers (the engine's object index and serial number), which tell "gone" without touching the object: the doors and elevators, the container doors, the creature list, the prop index and its id tables, the props followed from other players and the query-only crates, the crate inventories, the power modules, the rocket, the terminals, the signal sensors, the egg sacks, the cached player controller, the effect and swarm assets, and the actors waiting for their turn after beginning play. Also held now: the carried piece and the watched and awaited ones, the boats and their hulls, the other players' puppets and their parts (a world change only lets them go), the cables at other players' plugs, followed pieces and copies waiting for their boat, vehicles and their parts, ridden copies and their lamps, animation assets, montages and puppet anim state, the HUD marks, drone parts, lamps, placing previews, the tool in the hand and its effects, shots and sounds, hoops, the pause menu and Multiplayer window, the own character, inventories waiting to be saved, creature copies, taut and forced cables, the item cache of loose loot and the quest assets. Moving an object the DLL reports gone is no longer tried again from Lua. The walks over the module and prop lists that go on over several ticks skip what the DLL's live lists no longer have. Not yet tried in the game.
- Fix: a gyrocopter another player built was welded into the boat's hull in the other games and turned the boat round faster and faster until everyone was thrown off the deck (user 2026-12-18). A built vehicle is now left loose with its own physics, as the game leaves it, and the mod does not switch its physics; the gyrocopter's light (a child actor its parent makes in every game) is no longer sent as a placed thing, which gave every game a second light that went round as "changed, made anew".
- Fix: while another player flew the gyrocopter, its rotor blades stayed on deck where it took off in the other games (user 2026-12-18). The blades are no attached part but a physics body of their own, held to the rotor head by a physics constraint only (read live); the copy's hull follows the driver without physics and the constraint did not drag them along. While a copy follows its driver the blades now have their physics off and are placed at the rotor head each frame with the driver's turn; left to itself the copy gets their physics back.
- Fix: after the host died and took the game's own respawn, the station beside the boat stood twice in the guest's game, one inside the other, and the host's game stuttered from then on (user 2026-12-18). The game loaded the world anew without the empty level in between, so the mod saw no world change and reset nothing; placed things took the whole reloaded world (the station's containers, spawners, a rocket collector) for things the host had just built, sent them, and the guest made them a second time. The mod now holds the world's game state through the DLL and treats it being freed as a world change. A placed thing whose record is too large to send (a swarm handler's 2 MB) is no longer read again every second: 15 ms each read, 13 ms of every tick.
- Fix: fuel put into the gyrocopter disappeared again while it was being filled, and after a reload of the world its tank was empty (user 2026-12-18). In the guest's game the copy's tank did not take the host's level; the guest still noted the host's level as the one both had, read its own empty tank as a change made there and sent it back every round, and the host took it. The level both had is now what the tank holds after the set; a set that does not take is logged once and not sent back.
- Fix: a gyrocopter anchor line laid on the boat was taken away again 1-3 s later, each time, while the boat jumped and the gyro hopped (user 2026-12-18). The guest's game cannot plug a line with one end only, so its copy hung loose at the gyro's socket; with the guest standing by on deck it counted as taken off the gyro by the guest, and its removal went out and removed the real line. Taken off now means held in the player's hand.
- Fix: quest items the host made at the fabricator (the nixie tubes) could not be picked up by a guest once the host had carried them off and set them down (user 2026-12-18). The guest's copy had been fastened at the machine with the welded collision type and the weld tags; where it came to rest it got physics and collision back but kept both, while the host's game had taken them off on the grab. It is now loosened in full there.
- Fix: after a guest rejoined, about 20 cables hung loose in his game while they were plugged in at the host (user 2026-12-18). His game loads saved cables loose and plugs them in itself within seconds; the mod left those alone only when both ends were out. Cables loaded with one end in were plugged by the mod at once, which failed, and all of them ended with both ends out. In the first 20 s in a world such a cable is now left to the game too.
- Fix: when a guest joined, the boat went over to that guest and the host's machines then dropped their output frozen at the outlet instead of throwing it (user 2026-12-18). Three seconds after the join the guest's game let go of both gyro anchor lines (it cannot hold a line with one end only); that was sent as the guest taking them out, so the lines were removed in every game, and because a line out of the gyro's socket no longer looked like a gyro line, it counted as a boat's mooring line and the boat was taken over. A vehicle's anchor line that comes out with no hand on it is no longer sent, and a gyro line never takes the boat over, also when it is taken out.
- Fix: a guest who handled the boat's mooring lines kept the boat for good, though nobody was at the helm, and the host's machines on board dropped their output frozen at the outlet (user 2026-12-18). The one who sets a line still takes the boat, so the line pulls it in that game; the host now takes it back once that guest has not been at the helm for 30 s. A guest at the helm, or one who left it with the boat under way (throttle up), keeps it.
- Fix: a guest who joined while the host was sailing saw the gyrocopter fall off the back of the boat (user 2026-12-18). The host sent the gyro's place in the world; the guest's boat was not yet where the host's was, and the gyro was put 175 m away from it. A vehicle standing on a boat now has its place sent in the boat's frame (vrest carries the boat's key), and the guest puts it on its own copy of that boat, waiting until that boat is there.
- Fix: three wind turbines stood in one place on the boat (found 2026-12-18). A player who joined on 2026-12-16 and was set down far away saw four saved turbine blueprints and the modules around them load in the same second; the blueprints went, and each was taken as built into a module that had stood there all along (a turbine, a sonar, two switches), so every game got a second one of each and the host saved them. A module loaded from the save (tag Restored) is never taken as what a blueprint was built into. The turbines already doubled stay in the save: take the extra ones down in the game.
- Fix: a guest saw the laser shark but not its cannon come out, turn at the target and shoot (user 2026-12-17). The cannon is moved by the shark's anim blueprint from its own variables (AttackingRanged, HasTarget, TargetLocation, LookAtRotation, LaserAnimationBlendAlpha, read live), which it works out from the AI and its target, and a guest's copy has the AI off. The game that runs a creature now sends every plain variable of its anim blueprint while it fights and a few seconds after (read off the blueprint class, for every creature, changes only, all every 2 s), and the copies write them over their own after each update of the blueprint. The beam's effects were mirrored before; with debug on the copy now logs each effect it shows.
- Debug: the boat engines' sound inputs every 10 s with the debug log on (per engine its throttle, the sound's Throttle and EnginePartAmount, whether it plays, how many sounds play on the module, its cylinders), for the host's 20 % throttle that sounded louder than 100 % at a guest (user 2026-12-17); the host's game, read live while the guest steered, gave the sound the right value.
- Fix: the game lagged after a while in most sessions (user 2026-12-17, 22:47: lookups by path cost 600 ms in 5 s). The fast lookup by path through the DLL was turned off for the rest of the session the first time an object was in the game but not yet in the engine's tables: an asset being loaded as it is first used (a weapon or jet ski material, once or twice in every session of 25 reports). From then on every lookup of a thing not there cost the game's 12-20 ms again. Such a path now takes the game's answer and the DLL stays on; only more than 20 such paths in a session turn it off.
- Fix: a quest task the game's own logic checks by a trigger in the world was done for one player only (user 2026-12-17: "Bring 2 Talon ship sharks to bay 2 and get into the locked tower" green for a guest, open for the host). The task waits on a trigger (Shark_Room_2, a BP_PersistentOverlapTrigger_Actor_C) that each game checks by itself; the guest went into the tower room, the host's trigger stayed off, and the task sent over could not be completed there (the game's CompleteTask leaves such tasks alone). A trigger that stays on once triggered and turns on in one game is now sent and set in the others, so every game's own quest logic finishes the task; one not loaded yet is set when it is.
- Fix: a mooring line a guest tied to a creature (a dead shark) was not seen by the others. A guest's creature is a copy the mod summons, with a save id of its own, and the line went out on that id: the host had no such socket ("socket ... missing here"), its copy of the line stayed loose and was removed after four tries. A cable end on a creature is now named by the host's key in every game, and that key finds the copy shown there.
- Fix: towing with mooring lines (user 2026-12-17: a dead shark, a jet ski). The boat hardly moved or swung round what it towed. What hung on the line ran in another player's game (the jet ski in the game of the one who rode it last, the shark in the host's), and in the game that moved the boat it was a copy held in place with its physics off: the boat pulled on a fixed point ("stuck with throttle -1.00, 7 cm/s", no anchor, no line counted as mooring). Now what a boat tows by mooring lines, straight or through other things on lines, runs in the game that moves the boat: a jet ski nobody sits in, and a dead creature (its ragdoll; living ones stay with the host). Every game works out the same from the lines, and when the line is gone or someone else takes the wheel it goes on to them or back. The "protect boat at anchor" setting was not the cause: it was not on when the boat stuck.
- Fix: a player steering the boat stood, for the others, where they had taken the wheel from, not at it (user 2026-12-17). The place on the deck kept from walking was sent while driving; now it is where the game puts the driver at the wheel.
- Fix: a powered door or gate another player opened sounded switched on, off and on again while it moved (user 2026-12-17, the harbour gate). Its motor's positions went out along with its state, and every other game set them over its own motor's, so the door's sound started and stopped with each one. Positions now go out only for a door moved by hand (grabbed, or pushed and left standing); a door its motor moves sends its state, and each game's motor runs it with its own sound.
- Steering: who sits down at a helm another player is driving is got out again at once, as before, and now also told on screen who is steering. The debug log says with the boat's follow line whether the player moving it sits at the helm (user 2026-12-17: the host took the wheel at 21:38:55 while the guest was said to steer, and the log could not tell whether the guest's game counted as driving).
- Fix: a mounted cable the host built stayed green in the guests' games and was never built there (user 2026-12-17, 21:03). The game now writes its save record in another layout (every field with its name and type), and the DLL looked for the cable's settings where the old layout had them: "the record has no saved properties". It now reads both; in the new one the thing's own settings are the last block (components write theirs before it). Tested on records laid out as read from the game.
- Fix: the green route of a mounted cable stayed in the guests' games after it was built: hiding it called the game's detach with one value too few, and the error stopped the rest.
- Fix: two thick fuel hoses the host laid up a wall were never built in the guest's game, and one stood there green (user 2026-12-18). A new thing was sent only within 30 m of its origin, and a mounted cable's origin is its first end: the 33 m hoses had it at the top while the host stood at the bottom. The distance is now measured to the nearest point of the thing's bounds, for every kind of mounted cable alike (the game has 15: power, fuel, gas, water and data, each normal, thin and thick), and each far thing is logged, not only the first of its kind. The green one was the route before: the last route sent as the hose was built could not be drawn, and the guest kept the one before it; a route that cannot be drawn now takes the one before away.
- Fix: a data cable laid between two sensors close together was seen by nobody else (user 2026-12-17). Between sockets less than 1.6 m apart the game cannot plug a fresh copy (too many points for so short a way, which crashes the game, see 0.3.34); the copy was removed after four tries. It is now kept, drawn at the two sockets, and the sockets are joined directly, so the signal goes through as in the owner's game.
- Fix: the whale jerked about in the guests' games and nobody could walk on it (user 2026-12-17). Its body was put at the host's pose only with each new line, and the guest's game moved it in between (4 m off and 43 degrees turned at a guest). It is now put there every frame. That was not enough (user 2026-12-17, 21:30: across at the host, flipping between across and along at a guest): the guest's log showed the body going back to one and the same pose, 54.5 degrees and 4 m off, in one frame of four, while the host's turned from 9 to -14 degrees. The whale's skeleton has a physics body for each part, and only the first was turned off; the others went on simulating, asleep at an old pose, and pulled the body back there. Now every body of the skeleton is turned off at a guest. The debug log says every 10 s in how many frames the guest's game had moved it, and in how many a body of it had simulated.
- Fix: data cables the host re-plugged on the whale were gone in every game a moment later (user 2026-12-17, 20:40). A guest's game unplugged them to follow the host, could not plug them in again there, and after a few seconds sent them as unplugged by the guest; the host's game took that for the guest taking them away, removed them and gave their items out. An end that the other player has plugged in and this game could not plug (or that came out here by itself) is no longer sent as this player's, unless this player holds it in hand. Once this game has the other's plugs, every change is sent as before. Tested with the fake game, not yet in play.
- Fix: guests lost their whole inventory when the host saved one world into another world's slot (user 2026-12-17: the host saved a test world into the slot of the real one; the guests started there with the test world's start kit, and their real things were gone). A guest kept its things by the host's slot name. After such a save the guests went on under the new slot name and wrote the test world's things over their real ones in it. The host now gives every world an id: a world saved into another slot keeps its id there, so the guests in it keep their things, and the world that slot held before keeps its own under its old id. A new world gets a new id, so nothing a guest had in an earlier world of the same slot is taken for it. Worlds from before keep their slot name as id, so the files the guests already have stay in use. Tested with the lobby's fake game, not yet in play.
- A guest's inventory file is now kept once per world entered, before the mod first writes it there: as `guest_inventory_<host>_<world>.txt.bak1` (the newest) to `.bak5` in `ue4ss/Mods/CoopSync/io/main/`. To go back, rename one of them to the name without `.bak1` with the game closed.

## 0.3.34 — mounted cables and their laying route, whale and boat fixes, tool sounds

Network protocol 0.5.7-mp8: all players need this build (a guest can ask the host for a colour, tool sounds are sent, mounted cables and the route a player lays them along are sent).

- Fix: a guest could not send a bug report: the button stayed grey (2026-12-17). A coopnet built without the Discord address told the game at its start that reports go nowhere, and the game kept that also after joining a host that keeps them. coopnet now tells the game again whenever that changes.
- Fix: an oxygen canister set on the deck was there twice for the others (2026-12-17). A while after it was set down the game pulled it into the generator's socket by itself, with no hand on it, and that new place was never sent: the others kept it standing on the deck. A module the game of the boat's driver moves on the boat is now sent at its new place a second later.
- New: mounted cables of Update 8 (power, fuel, gas, water and data; normal, thin and thick) that a player lays and builds are built in every other game too, and taken away everywhere when one player takes them away (2026-12-17: a cable a guest laid was not there for the host). A cable goes out once it is built to its end; the other games make it the way the game itself restores a saved one: at its place on the boat, from the game's own save record, and plugged into the same modules, so it gets its clamps and carries power there too. At the host it is saved. Done without a list of kinds (`placed.lua`, `native/src/persist.hpp`): the next new thing of that sort comes over without a new mod. Tried alone in the game: a cable taken away and made again from its record as another game would send it, with that game's numbers in its ends, came back with its sections and all 11 clamps, plugged in at both ends (one of them a socket of the boat itself), in 3 ms. Not yet with a second player.
- New: the route a player is laying a mounted cable along is shown to the others, green while it can be built and red when it cannot (user 2026-12-17: "this laying mode the guests should see too"). The game draws that route as a tube on the player's character and tells nothing else of it; the mod's DLL reads the tube straight from the engine's memory (a few microseconds), sends its middle line relative to the boat when it changed (at most five times a second), and draws the same tube with the game's own material and colour in the other games, fastened to their boat. Tried alone in the game: the own route was read in under 0.1 ms and sent, and drawn again as if from another player in 1 ms, looking the same as the game's; not yet with a second player.
- Fix: a boat moored to the whale could not be driven (user 2026-12-17). A line to anything that moves by itself (vehicles, creatures, characters, known by the game's own Pawn class, not by names) no longer moors the boat: before, the line to the whale held the boat, calmed its turning and drew it toward the whale.
- Fix: the mooring line to the whale came off when a player joined (2026-12-17). The joiner's own line from the save came out at the boat while the mod was plugging it; that change was kept unsent and went out later with a change of length alone, past every check, and the host removed the line in every game. Plug changes now always go through their checks, and an end that comes out at a creature another game runs (there a copy placed every frame) is not sent.
- Fix: cables and hoses with one end plugged in were not seen by the others any more (Update 8 removed the game's TryEstablishConnection). The mod asks the game once whether the function is there; without it such a copy is kept with its end at the socket instead of being removed after four tries.
- Fix: the mooring line to the whale whipped about in the other games while it was taut in the owner's. A copy of a moored line now gets its length every frame, 20 cm longer than its span, after the boat and the creature are placed (before: every 0.5 s with 1 m of slack).
- The whale's copy also keeps its root (the capsule the platform hangs on) without physics, and the debug log gives the copy's body pose against the owner's every 10 s, to find why platform and body stood apart at the guest.
- Fix: a parked boat was carried kilometres out to sea when a player joined (2026-12-16, 23:23). The joining player was set down at their own place 2.3 km away, and their game unloaded the quay. There the line between the boat and the moored jet ski came out of its socket, and the mod took that for the player letting go of it. It sent that to everyone and handed the boat to that player, and the boat followed their game, where it was unloading. Modules and lights stayed behind, and the cables on the boat were unplugged or removed in every game. A cable end that comes out with no player within 50 m is now the world unloading and is not sent. A game takes over a boat only with its player within 52 m of it. A guest whose world then looked out of date (the boat 'close by' but not there) was sent through the title screen to join again; that came from the same jump.
- Fix: game crashes from cables (2026-12-16, 21:32 and 21:44, read from the crash dumps and the game's code). The game's function that plugs a cable into two sockets writes past its own memory when the cable already has more segments than the way between the sockets needs. The mod gave every copy its full length first and plugged it in after, so every copy with both ends in broke some memory: a crash at once with a long cable, otherwise possibly a crash later somewhere else. A copy is now plugged in first and gets its length after, and the function is not called at all for a cable that does not fit.
- Fix: a 12 m cable became 13.9 km long in the game of a player who respawned in another zone: one socket was not at its place yet while the zone loaded. Such sockets are now waited for (up to 30 s). A copy is at most 1 km long.
- Fix: the others did not hear a player's tool (user 2026-12-16: the Rhino dismantle tool). A tool plays on sound components of its own, which the other games never had. The DLL now tells of each new sound component as the game makes it, and the sounds play for the others at the player's hand. A sound not said again for 5 s ends by itself.
- The sounds of held things go over by what the game says of them, with no list of tools. Everything held counts except weapons that fire ammunition (the game's own class tells; their shots go separately). Going by the name left out the Rhino, which is a weapon run on fuel. Volume, pitch, range and the sound's parameters go over too, and so do its triggers: the Rhino's engine and blade are silent until the game sends them "ToolStart" (read from its blueprint). The DLL hears those calls as well (`CoopNativeHookName`, `native.onName`). Not yet tried in the game.
- Fix: an error in the log every tick for a dropped material whose root has no owner yet.
- Markers (user 2026-12-16): up to 100 m a player has the name above the head, farther off the marker, whether a wall is in between or not. Before, a look through the scene decided, and the name and the arrow took turns on a player walking right beside you. The marker comes at 100 m and goes again at 95 m. The range 100 m is no longer offered: it never showed a marker.
- Markers look cleaner and are smaller: the arrow is a filled triangle with a dark edge instead of two crossed bars, and a dot can be chosen instead. The Settings page shows a preview in the row, which follows a click at once (it was drawn once a second).
- Fix: a boat that jumps hundreds of metres in one step in the steering player's game is no longer followed by the others (2026-12-17). Twice in one evening a guest's game lost the area around the boat, its boat flew off for kilometres, and every game followed: the boat was gone, or wrecked with the host on deck. In all 116 bug reports the real jumps of a boat (docking) are 11.8 m at most and the wrong ones 1.2 to 6 km, so a step of more than 500 m now counts as wrong. The host then takes the boat over, and its place puts the boat back for the guest too; the other guests hold the boat where it is until the steering player's boat is near again. Only a jump of the host's own boat is followed, after 10 s. Not yet tried in the game.
- Fix: the other players saw only the platform on the whale's back, not the whale (2026-12-17). The whale swims by physics; its body is loose from the rest and held to it by a joint only. The other players' copy has its physics turned off, so its body stayed where the copy was made, while the platform, fixed to the rest, followed. The host now sends where the whale's body is and how it lies, and the others' whale follows it. In the host's game the body stays level while the rest with the platform rocks by up to 3 degrees, and surfacing pushes the body; so the others see the whale move as the host does. Only creatures with such a loose body send this, so far the whale. Should the game turn the body's physics on again later (a rejoined player saw the whale stand still while its platform moved), it is turned off again at once. The body stays loose from the rest as at the host: a test build fixed it to the rest, and a player climbing onto the whale was thrown 9.4 km away for a moment, together with the boat he steered (2026-12-17, 00:39); the game takes such a body's place relative to the rest for its place in the world. Creatures' tilt now goes to a tenth of a degree instead of whole degrees, so the platform on the whale no longer twitches. Not yet tried in the game.
- New: an arrow at the edge of the screen (user 2026-12-16). A player you are not looking at gets a small arrow in their colour at the edge of the screen, pointing to where they are, also when they are behind you. Near players get it too, up to the marker range (100 m with markers off). Look their way and the arrow goes, and the name or the marker is there again. Its own switch on the Settings page, on at first; hidden players stay hidden. It works like the game's own location markers, but with the mod's widgets: the game's markers on the players never showed. Not yet tried in the game.
- New: each player can choose their colour on the Settings page. Colours other players have are not offered, and the list follows who comes and goes. The host keeps the choice like the colour it gave.
- New: the Players page shows each player's colour as a small square in the row before the name.
- Fix: a teammate's name could not be read from afar at night or from below (user 2026-12-16): it was text in the world, which takes the scene's light and only turns sideways. Up to 100 m the name is now written on the screen, through walls too; the setting 'Through walls' turns that off for names and markers alike. Not yet tried in the game.
- Fix: a teammate on a ladder was gone, only the name stayed (user 2026-12-16). The game's ladder animation moves the body to the ladder it knows, and for a teammate's figure that was the world's origin (read live). The game's climbing sequences are now played on the figure instead. Not yet tried in the game.
- Violet is deeper: it could not be told from pink in the game.
- Fix: egg sacks the host's game removes 30 to 200 m from the host (the night water sacks it spawns around the moored boat) were taken for the world unloading them, and stayed in the guests' games with what hatched from them: 40 in a quarter of an hour at the Exodus station (2026-12-16).
- Fix: an egg sack that had only burst and was then removed for another player was taken away without the game's full destroy, so it could hang there again after loading.
- Swarm creatures killed by something a guest threw or fired count as that guest's kill when the thing belongs to the guest. Deaths by others are noted, so a copy made again shows in the log, and the host logs a guest's kill it could not do. Death lines are limited per 10 seconds instead of stopping after 20.
- Removed: F6 and the game's locator dots on the other players. They never showed in the players' games; the coloured names and arrows of 0.3.33 take their place.

## 0.3.33 — player colours and markers, join by double click

Network protocol 0.5.6-mp8: all players need this build (the host's player list carries each player's colour).

- New: every player has a colour of their own, and the name above the head is written in it (user 2026-12-16). The host gives the colours out and keeps them, so a player who comes back has the same one, and everyone sees the same colours (`colors.lua`). The Players page says which.
- New: a small arrow in the player's colour shows where a player is who cannot be seen, through walls too, or who is more than 100 m away. A player in view nearer than that has the name instead; the name no longer shows from behind a wall (`marks.lua`). Not yet tried in the game.
- New settings for it, each player's own and open to guests as well: how far the arrows reach (off, 100, 300, 500, 1000 or 2000 m; 500 m at first) and whether they show through walls. On the Players page the arrow of a single player can be hidden.
- New: a double click on a host on the Join page, or on a friend who hosts, joins.
- Fix: the Join page described itself with the Join button's text.
- README rewritten: the mod is a continuation of Bemno's original multiplayer project, for up to 8 players; credits, features and known limitations brought up to date.

## 0.3.32 — the link to coopnet in shared memory

Network protocol 0.5.5-mp8: all players need this build (`ring`, coopnet's marker below, is a new line kind of the mod's own link; it never crosses between games, but the protocol counts it).

- Fix: a crate on a pallet fell off when the pallet was lifted (user 2026-12-15). The game drops what lies on a lifted piece that has its "WeldChain" mark, and a pallet got the mark when it was welded to a deck; pallets no longer keep it (`stack.lua`). And a crate another player set down on a pallet was fastened to the deck instead of the pallet. Not yet tried in the game.
- Fix: a pallet that slowly slid over the deck was never welded down: the game wants it still for half a second first. One that keeps sliding is now welded by the mod with the game's own weld. Not yet tried in the game.
- Fix: the forklift's fork stood still in the other games, and what it lifted stayed on the floor there (user 2026-12-15). Height and tilt of the fork are sent now, and the load is shown where the driver has it; a player standing on it goes up with it (`forkload.lua`). Not yet tried in the game.
- Fix: a jet ski, forklift or gyrocopter another player drives made no engine sound and had no light (user 2026-12-15): without a driver in this game the game holds its throttle at 0. Engine, throttle and light, the jet ski's steering, the gyro's rotor speed and the forklift's horn are sent now and given to the copy (`ridden.lua`). Not yet tried in the game.
- Fix: the wind of a long fall was heard from a player riding a vehicle: the mod gave the seated character the vehicle's speed. Not yet tried in the game.
- Fix: recycler and fabricator output another player made, and stacks another player dropped, could hang in the air: the game switches a pile's physics off again when its count is filled up. The state is now set again at once.
- Fix: output that came out while the boat was under way stayed fastened at the outlet. It now falls once the boat lies still.
- New: a recycler another player feeds is seen and heard running in every game.
- Fix: a human seed that had come out of its capsule without the game's doing could not be picked up any more: it kept the capsule's "NoGrab" mark. A seed that lies loose now loses it after a few seconds (`seeds.lua`). Not yet tried in the game.
- Fix: a rested piece that was picked up or merged could be sent once more at the world's origin.
- Fix: guests crashed a few seconds after every join (user 2026-12-15, confirmed in the game). In some saves the cables load with both ends out and the game plugs them in by itself 4-5 s after the world has settled. The host's word for the same cables came in those seconds and the mod plugged them in as well; both crash reports show the point of a cable written into memory already given back. Such a cable is now left to the game for 20 s (`CFG.PLUG_WAIT`); one still out then is plugged in by the mod, one every half second. Its direction waits too.
- Fix: the game crashed when another player set something down on a loose piece only their game had (user 2026-12-15, a guest and the host in one evening; pallets). Such a piece has no save id, so its name in the sender's game went out, which no other game knows, and the mod asked the empty answer of the lookup for its name. The piece underneath now goes out first, as when grabbed, and the others wait for it before they fasten anything to it. Not yet tried in the game.
- Fix: asking an object that is not there for its name or class no longer ends the game, wherever the mod does it (`nullguard.lua`): it is a Lua error now, caught and logged like any other. Not yet tried in the game.
- Fix: a guest could crash as it was set down at its old place after joining (user 2026-12-15). Once a second the mod noted for bug reports what the player stands on and asked the ground's owner for its class without looking whether the owner was still there; the game does not survive that question. The four crashes of 2026-12-13 whose cause was open ended in the same spot of the tick. All such questions are now checked, and the crash crumbs name the mod's tick while it runs.
- Fix: a guest could crash right at the join while its world had no swarm creature yet (user 2026-12-15). As the zone's leader is named, the mod removed the copies it had made a moment before, and the game writes every removal into a list it only makes at its first tick with a creature. Nothing is removed any more before that list is surely long enough.
- Fix: guests could not hurt a robot that had come out during the session (user 2026-12-15). The copies made in the guests' games are now set up with the creature's data by the game's own function, and so have health.
- Fix: robots in the dry halls below sea level were treated as sea animals and never went for a guest, and a creature's shots never reached one. Being in the water now goes by whether a player swims, and the shots a creature fires at a guest are counted and dealt to them.
- Fix: laser traps that let robots out worked for the host only. Set off by a guest, the robots now come out for everyone.
- New: the doors of the large containers are shared (`cdoors.lua`, line kind `cdoor`). A leaf one player swings turns in every game, and a container that loads later gets its doors as they stand. Until now a grabbed leaf went out as a pose of the whole container, which stands still, so nothing happened at the others. Not yet tried in the game.
- New: the basketball hoop's score and the throw distance on its board are shared (`hoop.lua`, line kind `hoop`). Not yet tried in the game.
- Fix: a broken ventilation grate lifted by one player stayed at the others, or was there twice. Each game lays such loose pieces by itself, and the same one was only looked for within 2 m; it lay further off and a copy was made beside it. The only piece of that kind is now also taken from up to 6 m away, and a piece an area brings in later at a place where another player has lifted it is removed. Not yet tried in the game.
- Fix: guests got the "new unlock" messages and the quest to build decorations again at every join. The game does this whenever a skill is added, also one the player already had; the skills are now given back without messages and without starting their quest. Not yet tried in the game.
- Fix: swarm creatures a guest had shot were back at once (user 2026-12-15). A creature can die in the guest's game with no killer named; the guest then did not tell the host, whose creature lived on and was shown again. Such a death is now the guest's when it has just fired and the creature was where it aims. Not yet tried in the game.
- Fix: the creatures of an egg sack a guest hit were there twice, and each one killed was followed by another. What hatched in the guest's game went to the host as the guest's doing, beside the host's own hatchlings; it is now removed there, as for a stopped spawner. Not yet tried in the game.
- New (debug log): every 5 s where the creatures within 100 m of a player are: at the host with whom they are after, at a guest with how far its copy is off and whether it is shown. For a shark that attacked a guest who did not see it (user 2026-12-15, cause not found yet).
- Fix: with a jet ski in tow the boat could not be steered after the anchor was lifted ("Protect boat at anchor" on, user 2026-12-15). The tow line was taken for a mooring line, so the boat counted as moored under way: its hull stayed calmed (angular damping 20, read live), it took no damage, and the throttle did not lift the anchors. A line with a vehicle at one end, or between two boats, now moors no boat. Not yet tried in the game.
- Fix: an anchored boat suddenly heeled 6 degrees as another player's fabricator gave something out (user 2026-12-15). The copy of the output hangs on the hull without physics until it is linked, a tick or more; if the game gives it collision in that time, it pushes the hull and has no give. In the host logs of 12-15 December 41 of 964 outputs that came out with an earlier piece still there went with a jolt, none of 68 with a free outlet. The copy is now without any collision until it is linked, its hold is checked after the spawn and at the link, and the log says when it had to be put right. That the collision came back is inferred, not seen; not yet tried in the game.
- Fix: the sweep for pieces frozen in a boat no longer counts pieces already removed (still found until the next garbage collection); its log line names the pieces and where they are.
- Security: a player in the session could make the host's coopnet run the host's own commands. coopnet cut the game's lines with `bytes.splitlines`, which also cuts at a lone carriage return; a field a guest sent that the host's mod sends on (a swarm creature's) came out as a line of its own, so `\rsave|0|delete|<world>` in it deleted a world of the host and `\rsteam|0` ended coopnet (found by reading, tried in memory, never seen in play). Lines are cut at the line feed only, a line from the network with a carriage return is not passed on, and a local command with a field missing is logged and passed over instead of ending coopnet (and with it the session, at the host).
- Fix: coopnet's loop came round every 15 ms, not every 2. With the shared memory on, its pause was a wait on the game's signal with a limit of 2 ms, and Windows counts such a limit in clock ticks of 15.6 ms (measured: 15.4 ms). Everything that came from the network waited 7.7 ms on average for each hop (lines the host passes on, lines for a guest's game, acknowledgements, the next pieces of a world). The limit is now a timer of high resolution beside the signal: 2.1 ms.
- Fix: the world's transfer no longer brakes itself. The file pump sent one burst of 16 KB and then took its own bytes for still queued until Steam's numbers were read again 10 ms later; they are read fresh for a player who gets a file (about 1.1 -> 1.4 MB/s against a model of the link; with the loop above about twice as fast as the build before).
- Fix: datagrams from strangers on the LAN could fill coopnet's memory (frames far ahead of their turn were kept: 123 MB for one address) and keep a joining player out (256 addresses holding one frame each). A frame further ahead than a sender's window, or longer than any sender makes, is not kept.
- Fix: a switch, a cable's direction or a boat's paint could jump back to an old value at a guest who came back. While the host played alone nothing was noted in the store, so it kept the word from when the guest was last there; the guest then got the real value under that old number, and the comparison set the old value at the guest only, with nothing left to mend it. Changes are noted while alone too, and a snapshot of the host that says another value than the noted one counts as a change.
- Fix: a switch or door a player changed just before leaving stayed as it was for a guest still loading the world (the leaver's waiting lines were all dropped, while the store had already taken the word, so the comparison saw nothing to mend). The states of world objects are kept.
- Fix: a guest who left the world from a seat (boat wheel, gyrocopter, drone) wrote no inventory file: what went into a crate in the 20 s before sitting down was in the file and in the crate at the next join. The save on leaving reads the body the player sat down with.
- Fix: doors on a boat never took the other players' state. The door's path holds the number of the boat's level instance, which is another one in every game (it grows with each world loaded in a run): "door missing here" in every game of a session, and a lookup that found nothing every 3 s for the rest of it (370 at the host, 5.2 s of ticks, reports 20261214). The number is left out, as for the boat's sockets; a door not loaded here is taken from the list of doors when it comes and never looked up by path.
- Fix: the guest's inventory is read for its file over several turns. Read in one go it took 30-50 ms of a tick about three times a minute (92 of a guest's 5-s windows, reports 20261214). The file is written only if nothing changed while it was read; the save on leaving still reads at once.
- Fix: every module of the world (about 757) was walked in one tick every 3 s (recyclers) and every 5 s (terminals), about 3800 game calls each time. The answer is kept until a module is made or destroyed (`native.all` now gives its list a version). The first build of this kept nothing ("not kept" at every walk, the host alone, 2026-12-15): one module component without an owner threw the whole answer away, and there always was one. Such components are now kept aside and only they are asked again.
- Fix: a terminal whose path the game does not find (1 to 3 in the host's world, 2026-12-15) was looked up again every second, 15-30 ms each time while the DLL's answers are still checked against the game's, and its screen style was never sent. The poll uses the actor the scan found.
- Fix: one error line per session from a slot's map read through `GetSlot` ("attempt to call a nil value (method 'ForEach')", `boxes.lua`): there is nothing to read there, and that is no longer an error.
- Change: a joining guest is in the world sooner. All eight loads of a session settled after exactly the fixed 15.0 s, not when the world had calmed; the fixed part is 8 s now, the 5 calm seconds stay, and the log says when the last hitch was.
- Change: the repair scan's second query (the overlap, run beside the walk to compare) is off. 71 minutes at three players showed the two never agree, so it cannot replace the walk; it cost 4-5 ms every 5 s with the debug log on.
- Fix: a creature's beam or effect could end in "attempt to index a nil value (global 'UEHelpers')" (`npcfx.lua`).
- Fix (DLL): a position with a missing value would have put the object at the world's origin (the values after it read as 0); such a call is refused and Lua's own setter raises the error as before. The event of a hooked function no longer asks the engine for a serial number while holding the DLL's lock (a deadlock once the recorder is used), ending a watch only ends that watch (by its tag), and the per-call counters have a cache line of their own.
- Fix: following a boat is cheaper per frame for guests (reports 20261214: 1.9 and 2.7 ms every frame, four fifths of the mod's frame cost there). On frames where the hull is not placed, only the anchor cables are reset; the anchors are put under their spools when the hull was placed and ten times a second, their objects are no longer looked up by path every frame, and the sender's module anchors are compared twice a second instead of every frame. A boat seen from 40 m or more is placed only for steps that would show at that distance (0.07 cm at 40 m, 0.28 cm at 100 m); aboard and near, nothing changes. Also kept instead of asked again every frame or tick: whether the own pawn is a boat, the key of the boat underfoot, the list of throttle and wheel levers, and the hull's gravity check (hull only, all parts every 10 s). Not yet tried in the game.
- Fix: letting go of a crate no longer pauses the streams of every other piece this game sends: the 0.25 s wait that judges a release held back the whole tick (watched pieces, pieces awaiting the game's weld, streams that ran out, re-welds).
- Fix: a held piece the game unloaded no longer leaves its "held" mark for the next loose piece at that address (its removal by the game went out by item and place and took the others' real piece); a leftover "removed for another player" mark no longer swallows one real removal.
- Fix: poses of carried, watched and followed pieces read the boats once per tick or frame instead of about 26 game calls per pose (boat list, transform and key were asked again for every pose, twice for a watched piece).
- Fix: the F-move poll compares a fastened player box by its place on its parent (one read) instead of about 20 game calls per box every 0.5 s; the box list asks a box's class again only when a box was made or destroyed. A piece at rest awaiting the game's weld is looked at every tenth tick instead of every tick.
- Fix: loose pieces that begin play are tested against the boats and the player's distance before any machine is asked, and their path is no longer read; copies waiting for their owner's rest are no longer looked up by a path that is gone (154 slow lookups in one session), and a null root there is no error.
- Fix: modules taken off a boat are no longer queued for a re-weld at the games that follow it, and queued pieces are kept by handle: 26 lookups of gone paths in one tick (582 ms) are gone. A piece with a kept rest whose actor is already gone no longer logs "rest error ... nullptr" and is looked at again when it is loaded anew.
- Fix: a freeze of 1.3 s for everyone when a player sailed away from a base (the host's worst tick of the session, reports 20261214). The cable and module paths of the place that unloaded were looked up one by one (182 in one tick); now the first missing path makes a new walk or census due and the rest are not asked for.
- Fix: levels, machine states and socket modes waiting for a level-placed module that is not loaded no longer look it up again and again (up to 24 s of lookups per guest in one session, without end, since a level has no age). They wait at no cost and are applied when the module's census lists it; while they wait they do not expire.
- Fix: about 125 "machine ... does not exist here" warnings per game and session. A module being removed no longer sends its last state, and a late state for a module removed a moment ago is dropped quietly.
- Fix: a cable laid into the own body in the first minute in a world was taken for a loaded one and not sent (the fix of 2026-11-15 had stopped working: the own body's socket key reads `@jag#`). Also "wish cable ... ERROR" when a cable went away while it was being plugged in.
- Fix: the cable flow is read by the cable sweep instead of every cable looked up once a second in one tick (about 1350 game calls with 270 cables); cable shapes are only looked at for cables this game has sent (about a thousand game calls a second saved in every game); a cable end another player holds costs about 3 game calls a frame instead of about 16; waiting shapes are tried twice a second instead of every tick, and frozen copies are spread over ticks. Mooring timers and "socket busy" notes no longer outlive a world.
- New: the worlds mend themselves. Until now the checksums the host sends every 10 s only said that two worlds had drifted apart (and only for blueprints, doors and who runs a machine); the player saw a hint and had to rejoin. Now a guest whose doors, switches, machine states, cable directions, socket modes, paint, terminals, levels, box lids or machine owners differ from the host's asks for them (`heal`), the host sends what it has (`healset`), and the guest takes the host's word where it is the newer one and says its own again where the host never got it. The log says "repaired from the host" with the counts; after three tries without success the hint stands as before. Blueprints: see below.
- Fix: the world reaches a joining guest about eight times as fast. Every transfer ran at 165-168 KB/s whatever the lines could take (21 s for 3.5 MB, reports 20261214, no resend and no cut): Steam sends at its `SendRateMin`, 262144 B/s by default, and does not estimate here, so raising `SendRateMax` (0.3.x) had changed nothing. coopnet now sets the minimum to 2 MB/s. A slow uplink is not flooded: the file pump still hands over no new chunk while 160 KB to a player are unacknowledged. The log line at start names both rates.
- Change: less is sent for what nobody is near. Until now only creatures and parked vehicles were sent less often when far from every other player (`tiers.lua`). Now also: the own body (30 lines a second while moving, passed on by the host to everyone) goes out every 0.07 to 0.13 s when the nearest other player is more than 40 m away; a carried crate likewise; a driven vehicle on every fourth run at most (0.16 s); a boat with nobody else within 40 m is read and sent every 0.1 s instead of every tick. Each limit comes from what the receivers need (0.16 s playback delay, the 0.3 s after which another game's stream may take a crate over, three boat states in 0.6 s, a driver heard of within 1 s). Within 40 m everything is sent as before. A flown drone is never thinned. Falling and landing things are left as they were: their hand-over between games is timed too tightly.
- New: blueprints are repaired when the worlds disagree, not only reported: a guest that lacks blueprints asks the host for them (`bpask`) and the host says each again to that guest alone, with the placer's slot and its look; a guest's own blueprint the host never got is announced again, and a ghost or copy of a blueprint that is gone at the host is removed. A blueprint from the save that the host does not have is kept and stays reported: a repair never destroys one of the game's own. The "blueprints" hint now shows only after three repairs did not help.
- Fix: a machine a guest had claimed while the host never got the claim (`fabq` or `recin` lost) stayed reported as drift. The guest's repair now says the claim again without the job (`mclaim|<id>`): the host takes it when nobody has the machine, or answers with the owner it has.
- New: one store for all states (`net.lua`). The nine state kinds already shared one rule for two players changing a thing at once (a version, the lower slot on a tie), but only the version was kept, and each module had its own ledger or none. The store now keeps the state with it and a running checksum per kind, so every kind is compared and mended the same way with no extra walk. A guest gets the host's store once after joining (`heal|*`), which also gives it the version of everything changed before it came. See `docs/realtime-protocol.md`, "The shared object store".
- Change: the host lets in only its own build. `package.py` writes a build id (the version and every script, `buildid.lua`); `hello` and `welcome` carry it, and a guest of another build is answered with `refused|build`. Until now two builds with the same message kinds could play together, which gave bugs nobody could explain (on 2026-12-14 the host had a newer build than its guests more than once). Both see "The host runs a CoopSync build that does not fit yours". Run from the sources the id is "dev".
- Fix: guests did not see the host's creatures for up to a minute at a time (sharks at the boat, angels; 76 copies lost at two guests in a quarter of an hour, reports 20261214-235907). Every loss fell on the game's garbage collection, every 61 s and for all copies at once: the game had ended the copies long before, most within half a second of being summoned, and the mod learned of it only when the object was freed; until then it took the ended actor for the copy and placed nothing. Now the DLL hears each actor's end as it happens (`native/src/hooks.hpp`, UE4SS' EndPlay hook) and says why: the engine's reason and the script calls and callers it happened in go to the log (`npc: the game ended the copy of ...`). The copy is forgotten at once and made anew after 2 s, twice as long after each end in a row, 60 s at most.
- New: copies of the host's creatures are made by the DLL in one step (`native/src/spawn.hpp`, the game's deferred spawn): at the creature's place instead of in front of the player, with the life span off before the copy begins play, known at once instead of searched for half a second later. Summoned as before when the DLL cannot (`npc.COPY`).
- New: lookups by path are answered by the DLL through the engine's hash tables as UE4SS reads them (`CoopNativeFind`), where a path that is not there costs as little as one that is (0.16 us in the native test). From Lua each cost 12-16 ms (1100 of them in a quarter of an hour, half from the cables' poll). The DLL's answers are checked against the game's (the first 100 of each kind, then every 100th); one that differs and the session goes back to the game's lookup, with the path in the log.
- New, for development: the DLL hears the game's own calls (ProcessEvent and script functions, about 10 ns a call in the native test). `native.onCall(functionPath, fn)` tells a module of each call of a function instead of the module looking again every so often; `CoopNativeRecord` / `CoopNativeRecorded` list the functions called while something was done in the game, to find the one a switch, a door or a machine calls. The diagnostics line says how many calls a second are heard.
- New: CoopSync has a small C++ part, `dlls/main.dll` in the mod's own folder (no second mod). It links the mod and coopnet through shared memory instead of the files `out.log` and `in.log`: no file is read or written per message or frame any more, and coopnet wakes as soon as the game has written instead of looking every 2 ms. Each way moves over only once both sides can, after a marker line in its file, so no message is lost or comes out of order; without the DLL, or with an older coopnet, everything stays on the files as before. The DLL calls nothing in the game. Offline, a message goes there and back in 29 microseconds; the real `net.lua`, coopnet and DLL passed 3000 lines in order. In play since the sessions of 2026-12-14.
- New, for development: a read-only look into saves (`savedump.lua`, `native/src/savedump.hpp`). It loads saves into objects without loading a world and writes to the log which data blobs the player character has in each and which records hang on it. It is the first step towards guests starting with their own inventory already inside the world they load (`docs/guest-inventory-in-save.md`). It runs only when asked from the command channel, reads only, and stops on any count or address that does not look right.
- Fix: the Multiplayer button right after leaving a world did nothing until the game's "press any key" screen had come and gone. Each frame of the few seconds while multiplayer ends closed the window again (it opened and closed 15 times). The window now waits for that and opens once it is over.
- Fix: a moored boat is held by the game's own lines again, as in singleplayer. Up to now the mod held it (hull physics off, pulled to the quay and locked), lifted the anchor every 2 s while moored and kept damage off the hull. The game saved what it knew: the saves of an evening loaded with the barge drifting free, the lines off their sockets, and the damage the mod had hidden (a sea mine beside the boat). Now the game that moves the boat (the host, or a guest sailing in a zone of its own) lets its game moor it; the other players follow the boat as under way. A moored boat rides the waves as in singleplayer. `docs/mooring-by-the-game.md`.
- New: host setting "Protect boat at anchor" in the Multiplayer window (Settings, World; user 2026-12-14), on by default. While the boat lies at anchor or is moored: it takes no damage at all, knocks against the quay, rocks or the sea floor as well as sea mines, creatures and shots (user 2026-12-14), also for 30 s after the last line is let go (the damage guard of the old mooring, back with the game's own mooring; only the health is put back), and it rocks much less (the game that moves the boat raises the hull's angular damping to 20 through the engine's `SetAngularDamping`, reads it back each second and sets it again should the game have put its own back (the log says so), and puts the old value back as soon as no line is in and no anchor is down, so the boat leaves as usual). The hull keeps simulating; the game's lines and anchors hold and pull it as in singleplayer. With the setting off and the mod's old mooring, the guard keeps only knocks off, as since 2026-12-13. The host's world decides; guests get the value with the other settings (last field of `hset`) and see it on their page. Kept in state.json (`protectBoatAtRest`). How calm the boat gets (`CFG.CALM.ANGULAR` = 20; 4 in the first try was too weak, user 2026-12-14): the host alone on 2026-12-15 saw at most 0.2 deg/s in 35 minutes at rest; with debug output on, the log gives the largest turn rate every 10 s. The damage guard is not yet tried in the game.
- Fix: egg sacks destroyed in a player's own zone came back after save and load. A burst sack grows again until it is fully destroyed; the host took the burst from that player but dropped the full destroy that came after it ("already destroyed"), so its sack grew back and was saved whole. The full destroy is now done too, once. The log says which of the two came.
- Fix: enemies killed in a player's own zone came back after save and load. That player's game runs the zone's creatures, and the host, whose world is saved, never heard of the death. The host now keeps such deaths per world with no time limit (`npcDead` in state.json, at most 500, the oldest goes first) and removes the creature from its world when it finds it, without damage, so no second loot. Dead for everyone: every game hears each death (the health line goes to all) and removes its own living one with that save id for the rest of the session, so a player in another zone does not meet it alive either; a creature dead in that game too is left as the game's wreck.
- Fix: creatures are removed through the game's persistent subsystem (`DestroyActor`), which notes the removal for the save; the plain removal left them in the save. Also the sharks near the boat at load.
- Fix: the other players' puppets kept their save component, streaming source and the other parts the mod meant to strip (`K2_DestroyComponent` was given the component instead of its owner, which UE refuses). Puppets and the hidden backpack crates are now also marked never to be saved (`SetActorNonPersistent`). The same call was fixed for gear, drone, lamp and zap parts.
- Fix: the gyrocopter's controls (tilted rotor, wheel) are shown to the other players (user 2026-12-14). The driver sends the control parts' rotations with its position (field 12 of `veh`).
- Fix: a player sitting in the gyrocopter looked different to the others than to the driver (user 2026-12-14): the puppet played the jet ski's seated idle in every vehicle. Each game now sees which vehicle a player sits in and takes the seat pose from that vehicle itself (its `PossessedVehicleAnimationBlueprint`, linked into the puppet as the game does for the driver), so a vehicle added later needs no update. The seated idle stays for a vehicle without one. The driver's log names the vehicle's seat class. Not yet tried in the game.
- Fix: the others saw a player hold a weapon, but not where it pointed (user 2026-12-14). Each game reads the aim its own character's anim blueprint computed (`Pitch`, `Yaw`) and sends it with the position (fields 18-19 of `pos`, a line when it turned by 2 degrees); the puppet's anim instance gets the same values. The seat pose in a vehicle needs no input of its own: its hands follow the vehicle's parts, which the driver now sends. Not yet tried in the game.
- Fix: everything the mod removes from the world (pieces another player took, scrapped or recycled, cables, blueprints, frozen pieces, creatures) now goes through the game's persistent subsystem (`DestroyActor`, new module `persist.lua`), so the save knows it is gone; the plain removal let such things come back after load. A guest's hidden weather volumes and the mod's own helpers stay plain. The build ghost and the puppet's chest battery are also marked never to be saved. Not yet tried in the game.
- Fix: cables are plugged in through the game (`ConnectCable`) when both ends are known, as a player's plug-in is, and saved so; moving the ends onto the sockets and `TryEstablishConnection` stay as the fallback. An end another player pulls out of our own cable is unplugged through the game (`DisconnectCableFromSocket`) and the cable kept; before, it was destroyed and made anew with a new save id, and was gone from the save when that failed. Not yet tried in the game.
- Speed: the C++ part (`CoopSync/dlls/main.dll`) now holds the game's objects for the Lua mod as weak handles that never reach a freed object, and makes the setters the mod calls every frame itself: placing puppets (in the world and on the deck), NPC copies, vehicles and followed boats, the boat's hull, and the gyro's control parts. A call through the UE4SS Lua layer costs 20-75 us; through the DLL 0.25 us on top of the game's own work (offline test). The parameters are read by name from the game's own function the first time, and a setter that does not look as expected (floats instead of doubles, a missing name) is left to Lua; without the DLL everything stays in Lua (`native.lua`, `native/src/objects.hpp`). The persistent subsystem is also kept there, so a removal no longer walks the object list. Not yet tried in the game.
- Fix: cargo fastened on the boat and unfastened goes through the game's persistent subsystem (`AttachActor` / `DetachActor`), as the game attaches what it saves, so the save gets the hull as the parent; Unreal's attach and detach remain where the subsystem is missing or did not attach. Not yet tried in the game.
- Fix: the host keeps what a guest changed in a zone of its own that is not loaded in the host's game, in a file per world (`io/<role>/pending_<world>.json`, new module `pending.lua`): items taken there, egg sacks burst or destroyed there, and switches, machine states, sockets and cables (power wishes, which lived only in memory before and were lost after 20 min or when the host quit). They are made through the game's functions once the area is loaded on the host, spread over the ticks (at most 100 lookups a tick, one path lookup a second). At most 5000 entries; the oldest go first. Before, all of it was back (or missing) after load. Not yet tried in the game.
- Fix: a boat the host takes from a player who left with throttle on gets its throttle levers put to 0 through the game's lever (`SetValue`), so it stops for real and is saved stopped; the pin that held it in place stays only until the throttle has run down.
- Change: a boat tipped past 25 degrees (only in the first 15 s after the mod placed it) is brought back with the game's own upright force (`AddUprightForce`); only past 40 degrees, or where that fails, it is set upright as before. "Free the boat" in the pause menu first asks the game to relocate it (`AttemptToRelocate`); the lift and push back only where that did not move it.
- Change: a terminal's screen style from another player is set through the game's `ApplyStyle`.
- Speed: the search for a gun's muzzle flash, a walk over every Niagara effect in the world, took 60 to 110 ms in one frame (host alone, 2026-12-14, five times in 75 minutes while grinding and with the flamethrower). The C++ part now hears from the engine of every effect made (`FUObjectArray::AddUObjectCreateListener`, `native/src/created.hpp`) and keeps the newest of the watched class; at a shot only those are looked at, a few microseconds. Each gun type is learnt once for the session (before: again every 20 s). Tools are never searched. Without the DLL the old walk is left, but a gun with nothing found at two shots is not searched again.
- Speed: the polls that asked the game for every object of a class every few seconds (modules, inventories, fabricators, cables, boxes, loose pieces, NPCs, boats, vehicles, swarm spawners; 23 classes in 17 modules) no longer do. UE4SS walks only that class's objects, but each answer made a new Lua object of every one, hundreds per poll. The C++ part now keeps, by the engine's own create and delete listeners (`native/src/live.hpp`), what was made and destroyed of each watched class; Lua keeps its own list per class (`native.all`) and applies only those changes. An unchanged class costs one call (0.1 us in the native test). Without the DLL nothing changes.
- Fix: the new-objects call of the C++ part gave back up to 33 values; a C function may count on only 20 free Lua stack places. Now at most 13 (14 for the live lists).
- Speed: frames of 116 to 266 ms came on while grinding with the dismantle tool even with the muzzle flash search left out for tools (2026-12-14, second session): that search was not the only cause. The sound components of the held weapon are now counted only for guns (the tool adds sound and effect components all the time it grinds, and their list was read every frame), and a slow frame now logs where the time went (hand, rays, shots, effects and their rescan, with the counts).
- Speed: the slow-frame log found it: the held weapon's effect components were looked up by path every frame, and the path lookup of a spent one took about 5 ms (dismantle tool, 33 of them: 169 ms per frame, 2026-12-14). They are now kept by a handle of the C++ part (`native.keep`), which answers at once, also for one that is gone; without the DLL the path is used as before.
- Fix: the game crashed on quitting with the new-object listeners of the C++ part in (2026-12-14, LowLevelFatalError in UObjectArray.cpp): the engine wants every listener to take itself out of its list when the object array shuts down, and ends with a fatal error otherwise. They do now; the native test plays the engine's shutdown and fails when a listener stays.
- Speed: every lookup by path (`StaticFindObject` with one string, about 250 places in the mod) is answered from a handle of the C++ part once the object was found: the game no longer parses the path and looks up each part on every call. A gone, renamed or never-found object is asked of the game as before (later in this version of the DLL's own lookup, `CoopNativeFind` above), so the answers stay the same; handles of gone objects are let go in a sweep. Lookups slower than 0.5 ms are counted by the line that asked and logged with the diagnostics ("slow lookups by path"), so the remaining slow places show up in play. Without the DLL nothing changes.
- Speed: the first play with the lookup report (2026-12-14) showed that hits now come from handles (about 4000 every 5 s) and that a lookup of a path the game does not find costs about 13 ms. The weapon in the hand was such a path: shots.lua and zap.lua looked it up anew several times a second and never found it (up to 165 ms in 5 s). gear.lua now hands over the weapon actors themselves (`handActor`, `weaponActors`), so no lookup is needed.
- Speed: egg sacks sent by the host (ocean.lua) are kept by a DLL handle: one gone with its area was looked up by path once more, about 25 ms for a path not found, 200 times in an evening (5.5 s in all, 2026-12-14).
- Fix: another player's rifle hung at the hip and his shots were neither heard nor seen (user 2026-12-14). The weapon's own arm-pose layer (`EquipmentAnimationBlueprint`, pose type, aiming amount) is now sent with the equipment and linked into the puppet; the shot sound is also found on the weapon data and as a MetaSound (the bolt gun had none the old way, so no shot was sent), and a weapon without one is asked again when it changes; a ballistic shot is seen by the ammunition going down, and the muzzle flash sits on the puppet's weapon. The first try never sent the pose (seen in play, 2026-12-14): `GetLinkedAnimLayerInstanceByClass` was called with the anim instance's two parameters, while the mesh's own takes the class only, and UE4SS refused it each second; the test fakes now refuse a second argument too.
- Fix: the gyrocopter's rotor disc did not tilt or spin right for the others; the propeller meshes are sent too, the spin goes as a rate the copy turns on its own each frame, and the copy's parts are set every frame through the DLL. The place of a vehicle nobody drives and its condition now come from the host when someone joins and when it comes to rest elsewhere (`vrest`): a parked gyro stood elsewhere for a guest until he got in, and a rejoined guest's gyro was broken while the host's was whole. A gyro's anchor line (hook end loose by design) is no longer removed as a line that never got into both sockets, and laying one no longer takes the boat over. Not yet tried in the game.
- Fix: the gyro's rotor tilted far more for the others than the game does, and after the driver got out it went wild and damaged boat and gyro (user 2026-12-14). The driver's flight inputs (rotor speed and commanded tilt) were written into the other games' gyro: its own logic tilted the rotor again on top of the sent pose, and the game that took the gyro over after the exit flew it with the inputs left in it. They are no longer sent or written; the copy shows the parts' poses only. With debug on, a copy logs when its tilt part does not stay where it was set.
- Fix: a creature dead at its owner swam on at the others (user 2026-12-14: the laser shark killed at 23:01 was dead at the host, alive at one guest). The copy only noted the death ("stays as wreck"); it now also shows it with the game's own death visuals (`OnVisualizeDeath`: ragdoll and effect, no damage, so no second loot).
- Fix: the owner's game no longer sets a dead creature on a player (the laser shark "chased" player 3 every few seconds after its death).
- Fix: npcfx on the copies looked components up on the game's wrapped list values; every effect at a named part failed ("attempt to call a nil value (method 'GetFName')", a guest's log 2026-12-14).
- Fix: after another player got out of the gyro, its rotor flailed and tilted wildly in the other games and hit the deck (user 2026-12-14, still after the flight-input fix). The driver's game measures each spinning part's axis anew from every pair of frames; running down, the tilt's own changes were most of the measured turn, so the axis swung around and the copy took the spin for tilt. The copy now keeps the first axis measured at a clear spin (360 deg/s or more, snapped to the part's nearest own axis) and of later measurements only the turn about it (`vehicles.lockSpin`); slower turns before that are interpolated from the samples.
- Fix: after deaths while sailing the revived host fell through the deck, could not walk or swim and fell out of the world (user 2026-12-14, three times in a row; read live: the capsule without collision, profile Custom, mesh animated). The revive puts back the body state taken at the first look at the character, whatever it was doing then; the 22:05 revive the same day was fine. The state is now only taken from a walking character (no ragdoll, capsule colliding, not in a seat or vehicle, walking, falling or swimming) and logged; the state after the revive is logged; for 30 s after a revive the body is watched and, if the capsule collision changes or the mesh turns ragdoll again (not in a seat), logged with the tags and put back, at most five times. Without a taken state the revive says so as an error.
- Fix: creature copies (shark, angler) vanished for guests 1 to 45 s after they were made and were summoned again, 34 and 42 times in a quarter of an hour (reports 20261214-235907); the others did not see the creature. A copy was followed by its path, and the fallback by address never found one (no "is now named" line in any report since 2026-12-12). Each copy is now also kept by a weak handle in the DLL, which follows it whatever its name; when that handle is gone too, the log says the game removed the copy and after how many seconds.
- Fix: a cable naming a socket that is not in this game wrote a Lua error to the log each time (`power.lua`, attempt to index a nil value 'sock'); it is now simply not ready.
- Fix: a gyro line laid by one player stayed in view at the others after someone else took it off, and later lines were missing there (user 2026-12-14). The game where a copy was taken off the gyro removed it without telling anyone: in the other games the old line stayed, held the gyro's socket, and every later line into that socket failed four times (`TryEstablishConnection false, now false|-|-`) and was removed. Taking a copy off the gyro now goes to its owner, who removes the line for everyone, and an old copy still in the socket makes room for the newer line (`power.busyFor`). Not yet tried in the game.
- Fix: a gyro moored by one player was moored in that game only: moored by a guest, the host could fly off (user 2026-12-14), and the others saw the line go into the deck without its orange anchor piece. Read live: the line's hook end hangs on an actor of its own, `BP_Hook_Attachment_C` (/Game/Blueprints/Cables/), which the game places on the deck and fastens to the boat; the mod sent the line with a loose end only. The owner now sends the piece's pose on the boat and the line end's pose on the piece with the line (`cable` field 15, empty without one), also when the game sets the piece after the line went out; the others make the piece (loaded if not in their world yet; at the host as the game's own runtime actor, so it is saved), put it at the same place on their boat, fasten it there and hang the copy's end on it. It goes with the line (checked every 2 s) or when the owner's end is off it. After loading, a saved line is hung on the piece it lies at again. Not yet tried in the game.
- Fix: another player's gyro anchor looked different: only the line going into the deck, without its end piece (user 2026-12-14). Read live, the copy's hook end lay about 20 cm inside the deck (Z 367/375, deck about 390). A loose end lying somewhere is now put on the surface under the sent point (traced down from 60 cm above, bisected as drops.lua does, `power.onSurface`), traced again only when the sent point moves.
- Change: a guest whose CoopSync speaks another set of messages than the host's (`WIRE_SIG`) is no longer let in. Until now a different version only showed a warning, and the protocol version (`0.5.5-mp8`) stays the same until a release while the messages change, so two builds of one version did not even warn; the games then misread each other's lines. `hello` and `welcome` now carry `WIRE_SIG` last; the host answers a guest that does not fit (or is older than this check) with the new `refused|wire|version|sig` instead of `welcome`, and a guest welcomed by a host that does not fit leaves. Both see "The host runs a CoopSync build that does not fit yours" (all 13 languages).
- Fix: the scope's laser beam and its hit dot (`SM_Weapon_Scope_Beam`, `SM_Weapon_Scope_Laser_Hit`) are no longer in a player's equipment list. They change length every frame the weapon moves; each change sent the list again and rebuilt them on the other players' figures (502 rebuilds in 15 minutes in a guest's log), and they took the two places per pass the weapon's own meshes waited for, so a drawn weapon came late or partly. Skipped by name (`gear.CFG.SKIP_MESHES`); the laser is not shown on other players.
- Fix: after a death and the mod's respawn, the player character was in no save any more, and the next load gave a new, empty player: the host's things were gone (user 2026-12-14; also the open cause of 2026-12-13). The game, which only offers loading a save after a death, tags the dead character `NotPersistent` (the persistent subsystem's `SetActorNonPersistent`); the mod revived the same character and left the tag on. Found by dumping the saves (the character in the save before the death, in none after) and in play (the tag on the revived character, `IsPersistentActor` still true). The revive now takes the tag off.
- Fix: a host whose save holds no player character (one written after such a death, before the fix above) gets the mod's copy of the carried things back at the load, once, instead of only a warning. Seen by prog.lua refilling the vault ("skills added again") together with an empty player; the game has none of the things then, so nothing is doubled. The vault lines are left to prog.lua. Other short loads stay a warning with the copy kept in `.bak` (2026-12-13).
- Fix: a creature's ranged attack on a guest did no harm (user 2026-12-14: the laser shark shot at a guest, the host saw the beam, the guest took nothing). The creature's AI runs in the host's game and its hits land on the guest's puppet there. The host now passes damage to a puppet on to that player as a bite (`npcbite`), when one of its creatures has that puppet as its target, summed per tick. Who dealt the damage is not read (that read crashed UE4SS before).
- Fix: a creature's attack was seen only in the game that runs the creature (user 2026-12-14: the laser shark's beam). New `npcfx.lua`, for every creature, driven by a table (`CFG.ATTACK_FLAGS`: AttackingRanged, WeaponAbilityActive, AttackingMelee, SpecialAttackChargeActive): the leader looks at creatures that have a target, and sends when one of their own effect components is switched on or off (`npcfx|key|c|name|1/0`) and the effects spawned on them while they attack (`npcfx|key|s|id|asset|component|socket|loc|rot`, ended with `x`); the copies do the same on their copy. Effects are heard of through the DLL only while a creature attacks. With debug on, each effect found is logged with its asset. Not yet tried in the game.
- Fix: other players saw a bolt-gun shot but did not hear it (user 2026-12-14; the log said "no shot sound in 3 places"). The weapon's data holds no shot sound; it plays them on a MetaSound of its own audio component. That component is now the last place searched (a plain sound there only while it plays).
- New: the Exodus rocket (`rocket.lua`): its methane, oxygen and power hatches, its door and its console (countdown, abort, start) are synced, host first; a hatch toggled by anyone plays for everyone. power.lua knows actors with several modules (the rocket has three); before, only the first was synced, and the host refused a guest's oxygen line. Not yet tried in the game.
- Fix: the fill of a backpack (fuel backpack and the like) was lost when a guest rejoined: the guest's inventory file kept only the item's bytes, not its module state. It now keeps it (the live amount of a worn one) and writes it back after the rejoin; old files still load. The first try still saved it empty (error at boxes.lua:137 in play, 2026-12-14): `GetSlot`'s out struct comes back as a plain Lua table whose map cannot be read; the map is now read from the inventory's own `Items`, as for handing items between players, and the test fakes the game's plain table.
- Fix: the rolling ball robot stayed curled up for the guests while it fought unfolded at the host, and could not be hurt there; its form (`bLocked`) now comes with the npc line. Not yet tried in the game.
- Diagnostics: buoys (a buoy a guest stood on was not there at the host, 2026-12-14): the host logs each buoy's first place sent, a guest each host buoy it does not know by id. The boat's recycler (louder for a guest while it worked): the sounds a recycler plays are logged when they change, with whether it runs in this game. A fabricator's working sound (not heard by the host playing alone, 2026-12-15; read live, its two audio components play all the time, idle too, so they say nothing): the blueprint's `IsPrinting` is logged when it changes, with the job, the pause and the distance to the player.
- Fix: a box picked up raised an error once in the check whether it was moved by hand (its attach parent was an empty object, not none).
- Log: the first set through the C++ part, and any the C++ part does not take, are logged once per setter.
- Docs: `docs/world-changes-stock-take.md`, every place the mod changes the host's world, rated real or faked, with the game function to use.
- Fix: sea mines that blew up at the moored boat did no damage (user 2026-12-13). While a mooring line is in, and for 30 s after, the mod gives back any health the boat loses, against the knocks on the quay. That took back the mine's damage too. A hit whose cause is something other than the ground or a boat (a mine, a creature, a projectile) is now let through; knocks are still kept off. With the debug log on, every hit on the boat says its cause (`boat …: hit … by …`). Overtaken on 2026-12-14: since the game moors the boat itself this guard runs only with the mod's old mooring (`boat.gameMoors` off), and with "Protect boat at anchor" on (above) a mine's damage is kept off again, as the user then asked.
- Fix: materials and parts turned up in the host's backpack without the host picking anything up, and were gone from a guest's (user 2026-12-13). A blueprint lacking materials asks a player near it to give them; for the blueprints that came with the save the host asked whenever a guest stood within 15 m of one, wherever the host was. The guest building there gave its materials to the host, whose game did not use them. Now a game asks only when its own player is within 5 m of the blueprint and no other player is nearer. Not yet tried in the game.
- Diagnosis: the host's game crashed inside UE4SS while mod Lua called into the game (user 2026-12-13 19:01, reading address 0x10; the same crash on 2026-12-12 04:09). The crash crumbs ended with `bildruta: klar`: the mod's tick and frame were done, so one of its other hooks was running, but not which. Every hook now writes its name into the crumb file's in-place line on entry and exit (`hook <function>: inne` / `klar`, after-callbacks as `(after)`), the same line the frame hook uses, so the file does not grow. Measured: 5.9 µs per hook call; the busiest hook (the animation blueprint, twice per character and frame) costs about 0.7 ms a second with one other player.
- Fix: the barge flew away after the last mooring line was released (user 2026-12-13): it rose at 0.8 m/s to 47 m and sailed on in the air. Its hull and all 20 of its parts simulated physics with gravity off, so the jolt of the release sent it up and nothing brought it down. Who turned gravity off is not known; the mod never does. When the mooring is released, and once a second while this game moves the boat, gravity is turned on again on every simulating part, with a `[WARN]` line when it was found off (later in this version: the hull each second, all parts every 10 s, see the entry on following a boat above). Set down by hand in the game, the boat floated again at once. Not yet tried in the game as a build.
- Fix: a vehicle built during the session (the gyrocopter, user 2026-12-13) was a different vehicle in every game. Vehicles were keyed by their save id, and a vehicle built now gets another one in each game (the host's `v-…3054`, the guests' `v-…2920` and `v-…1296`): a guest who sat in it sat in its own copy, nobody else saw it move, and only the builder could fold the rotor. Vehicles are now keyed as cables and drops are (`props.wire`): the builder's tagged id in every game. Vehicles from the save keep their id. Not yet tried in the game.
- Fix: the host crashed when a guest got into the gyrocopter (user 2026-12-13). The guest's copy went into the deck recycler a second after the guest got in, its gone message removed the host's real gyrocopter with the guest seated in it, and the host crashed. A gone message for a vehicle someone sits in (`IsPossessed`) is now ignored with a warning. Why the guest's copy got recycled is still open.
- Fix: the host lost its equipment (user 2026-12-13). At every load this evening the host's world gave only 5 items, and the mod put its own copy of the host's player back, item by item: a list of "new" items each time, and 29 vault items failed every time. The save sent to a joining guest was written before that put-back, so the next load was short again. The mod no longer puts anything back for the host: the game alone keeps the host's things (one exception since: a save that holds no player character, above). Its copy stays as a backup; when a load gives far fewer items it is kept unchanged (and in `.bak`) with a warning in the log. Why the world gave only 5 items was found the day after: the character was in no save after a death and the mod's respawn (the `NotPersistent` entry above).
- Fix: a sea mine dismantled by a guest went into its backpack again, as two 200 kg mines instead of iron and copper ore (user 2026-12-13, the third time). The guest's mine was a copy of the host's that the mod did not know as a world piece, so the scrap guard kept it. A sea mine is now always left to the game to break, whatever its origin.
- New, for development: a file `report_dir.txt` in the CoopSync folder naming a folder (for example `C:\_\`) keeps the bug reports there instead of posting them to Discord. A host with it tells its guests (a new capability in coopnet's handshake, which older coopnets ignore), and their reports come to the host's folder as a file over the session, named with the player's slot. Each zip holds the report's message as `message.txt`. Without the file nothing changes.

## 0.3.31 — logs and file names in English only, one log module, fixes from upstream 0.2.48 to 0.2.54

Network protocol 0.5.4-mp8, as in 0.3.30. All players need the same build all the same: a guest sends `fabq` from a new place (0.3.29 below), `queststart` is new, and installed mods are compared a little differently (see mod sync below).

This build also holds everything of 0.3.29 below, which was never released on its own. Where 0.3.29 and an upstream change touch the same code, ours stays.

- Fix: a guest who joined while the host carried a crate or battery on the back (the game's back slot, V) had it on its own back too. A guest plays in a copy of the host's save, whose character is the host's; the mod gave the guest its own inventory, battery and health, but left the back slot alone. The guest's game then took the crate for the guest's own and ignored the host saying it was on the host's back. Right after the world loads, the guest's game now lets it go and hides it there, as for any crate on another player's back; the host's figure carries it.
- Fix: the bug report button stayed grey with the 0.3.31 test builds: they were built without the report address. Built with it again.
- Diagnosis: since 0.3.31 the host's world loads with an empty player (no weapons, lamp or backpack); the mod puts everything back from its copy after 20 s, which the game shows as new items. The cause is not found yet. The host's log now says what the player holds, per inventory, 1, 5, 10, 19, 25, 40 and 60 s after the load (`player: … s after the load`).
- Fix: a quest one player got (at a terminal with the clearances, by a find) was that player's alone; the others did not have it and only saw it finished. A quest that becomes active in one game is now sent (`queststart`, a new line kind) and begun in the other games where it is not running or finished yet (the game's `BeginQuest`). A quest that starts over after it was finished stays each game's own matter.

  Tried alone in a test world (`bench/probe_queststart.lua`): `BeginQuest` began a quest the game lets the player accept. Not yet tried between players, and not on a quest whose prerequisites the other player lacks: when such a quest does not show up within 10 s, the log says `quest … begun here on another player's word, but it did not start`.
- Faster: assets are loaded in the background instead of holding the game. Another player's montage (57 ms the first time), the meshes and materials of their equipment, a cable type nobody had nearby and the electric pistol's beam material (24 ms) were loaded with UE4SS' `LoadAsset`, which stops the game until the asset is in. The mod now asks the engine for them with its own "Async Load Asset" and takes them a few ticks later (`assets.lua`).

  A piece of equipment, a cable copy or a montage appears when its asset is in; a beam is drawn without its material until then. What does not come within 5 s is loaded the old way, and so is everything once one of the engine calls fails (one `[WARN]` line says so). With the debug log on, every asset says how long it took: `assets: … loaded in the background after … ms`.

  Tried in the game alone (`bench/probe_asyncload.lua`): three materials came 15 to 24 ms after a call of under 1 ms. Not yet tried in a session with others. The other places that load an asset (about 25, mostly once per world) still use `LoadAsset`.
- The mod and coopnet write their logs in English directly. Until now every line was written in Swedish and looked up in a translation table for an English log; the tables, the lookup and the log language choice are gone (`logLanguage` in `state.json` is no longer read).
- Every log line carries its level in the same form: `[ERROR]`, `[WARN]`, `[INFO]` or `[DEBUG]` (was: no mark, or `[debug]`). An error line is written to disk at once.
- Inside: all modules log through one file (`log.lua` in the mod, `log.py` in coopnet), which alone decides what a line looks like. `props.lua`, `power.lua` and `boat.lua` keep their settings in one table instead of a local each (Lua's limit of 200 locals).
- Saved data keeps working: a friend list or a guest inventory file written by an older version is read as before.
- The Swedish file and folder names are English now. What exists under an old name is moved to the new one at the first start, nothing is deleted:

  | until 0.3.30 | now | where |
  |---|---|---|
  | `.borttagna` | `.deleted` | `Saved\CoopWorlds`: deleted worlds, and singleplayer files the guard set aside |
  | `.kopior` | `.backups` | `Saved\CoopWorlds`: the game's backups of the multiplayer worlds |
  | `.vakt` | `.guard` | `Saved\CoopWorlds`: the guard's copy of the singleplayer saves during a session |
  | `_klient.sav` | `_client.sav` | the guest's copy of the host's world |
  | `byggklasser.txt` | `build_classes.txt` | `Mods\CoopSync` |
  | `spion_funktioner.txt` | `spy_functions.txt` | `Mods\CoopSync` |
  | `io\gammal_docka.txt` | `io\old_puppet.txt` | `Mods\CoopSync` |
  | `io\<role>\svar.txt` | `io\<role>\reply.txt` | the test bench's answer file |
  | `guest_inventory_namn_…txt` | `guest_inventory_name_…txt` | `Mods\CoopSync\io\main`: a guest's things by the host's player name |
  | `namn_…` in `guestPositions` | `name_…` | `state.json`: a guest's place by the host's player name |
  | `#kropp|…` | `#body|…` | first line of an inventory file (battery and health); the old line is still read |

  A session that was cut off under an older build (a crash) is still undone from the old guard folder. The uninstaller looks for both names.

From upstream (Bemno 0.2.48 to 0.2.54), carried over by hand where it fits eight players:

- Dead objects no longer throw into the log (0.2.48): a merged-away crate, a tool whose actor is gone or a puppet's lost component answer "not there" (`alive.lua`), in the crate, gear and power socket code.
- A big step of a followed boat is taken in pieces of 1.5 m instead of one jump (0.2.49); a real jump of more than 30 m (docking, a quest) is still put at once.
- Enter no longer presses the pause menu's Back button while the Multiplayer window is open (0.2.48).
- The host loads the world around a far player with a helper actor instead of the puppet's own streaming source (0.2.51). With the puppet's own, a save made meanwhile could put the host at that player's place when the world was loaded again.
- Loose pieces are looked at by their actor, not looked up by name (0.2.51): a name that no longer exists took about 40 ms to fail, with thousands queued when a far place loads.
- A camera, nest or creature destroyed 30 to 200 m away is removed for the others too (0.2.52); before, anything over 30 m away counted as the world unloading.
- Loot from the save that streams in when a player comes near is no longer sent as new, and no longer removed as "not the host's" (0.2.54).
- A crate another player sets down on a moored boat is welded at once instead of falling through the deck while the lines pull the boat in (0.2.54).
- An egg sack burst by a player leading a zone of its own is burst in the host's world too, so it stays burst after save and load (0.2.54).
- Each mooring line holds only its own boat (0.2.54): mooring the barge no longer holds the Surface Runner.
- Mod sync: the marker file `enabled.txt` no longer counts into a mod's fingerprint, so a successful install is not followed by "installed but different" (0.2.50).

Not taken over: the Mods menu in the options (0.2.50, 0.2.54) and the autosave "never" option, which belong to upstream's menu; the removal of the old mesh puppets (0.2.50), kept here as a fallback for eight players; "alone far from the host" (0.2.51), which the zones already do; and the used-up spawners of far kills (0.2.53), which needs two new line kinds and a look at how zones and spawners meet first.

## 0.3.30 (not released on its own, part of 0.3.31) — realtime protocol v2

Network protocol 0.5.4-mp8: all players need this build. See `docs/realtime-protocol.md`.

## 0.3.29 (not released on its own, part of 0.3.31) — uninstall from the setup, refresh the friend list, respawn from Help

No protocol step of its own: a guest now also sends a fabricator queue the game did not report (`fabq` from the queue watch), which is part of 0.5.4-mp8.

- New: uninstall. Run the setup with the mod already installed and it asks whether to install / update or to uninstall. Windows' list of installed apps leads to the same uninstaller.

  It asks whether the mod's own data (friend list, host settings, what players carry, logs) and the mod loader UE4SS should go too. UE4SS stays when other mods use it. Multiplayer worlds and singleplayer saves are never touched. It waits until the game is closed, and warns when the last session was cut off and the safety copy of the singleplayer saves has not been put back yet.
- New: "Refresh" on the Friends page, in a world and on the title screen. It asks all friends and Steam friends again at once; Steam friends who no longer run the mod go off the list after 5 seconds instead of up to 40.
- Fix: near a station with hundreds of machines, both host and guest froze for up to a second per tick for half a minute. Reading every machine's on/off state near the player now has a time budget per tick and goes on in the next one.
- Fix: breaking a sea mine (or another piece of the world) with E put it into the backpack, two mines weighing 2000 kg, instead of scrap. The guard that keeps items from being scrapped by mistake now only covers what the mod syncs: other players' drops and copies, and weapons. Pieces of the world itself that the host shares (ocean trash, sea mines) and their copies are left to the game.
- Fix: a guest queued ammo at a fabricator and nothing reached the host: the game did not report that queue to the mod, so the host's fabricator stayed empty and the guest's game threw the finished ammo away, waiting for the host's. The mod now also watches the queues of fabricators near the player and sends what was added without the game reporting it.
- Fix: the others did not hear a player's shots (user 2026-12-12). The figure played the shot, but the game plays the shot's sound from the weapon's data in the shooter's game only. The shooter's game now sees a shot as the ammunition in the weapon in its hand going down and sends the weapon's shot sound (`shot`); the others play it at the shooter's figure. A reload is no shot. Weapons without ammunition (water jet, tools) stay silent for the others. Not yet tried in the game.
- Fix: a seed put into a human pod was only fastened to the pod in the other games, so their pod said "no seed" (user 2026-12-12). A player there put a second seed into that pod; in the first game the two pushed one seed out next to the pod and the other pod was empty. An item welded onto a part with a snap socket (the human pod) is now put where the other game has it with its physics on, and the pod's own socket takes it in. Not yet tried in the game.
- Fix: the boat stopped dead at sea, as against an invisible wall, each time a guest used the recycler on board (user 2026-12-12/13; in single player the machines work while sailing). The copy of the guest's machine output was spawned in the host's game without physics and not yet fastened: a fixed block in the world that the moving hull ran into. A copy of a drop on a boat is now held to the boat (query collision only) from the moment it is spawned, and let go just before it gets physics.
- Fix: a guest's game crashed while the player stood still (user 2026-12-13). The game removes a summoned angel a minute after it appeared, and the mod moved the host's copy in the frame it was being destroyed. A copy being destroyed is left alone, the movement component kept for a copy is checked before use, and a summoned copy gets no life span (it lives as long as the host's NPC). Not yet tried in the game.
- Fix: the host's game stuttered at the wheel at sea, ticks up to 200 ms (user 2026-12-13). While the world streams in, looking an object up by its path takes 20-25 ms, and the crate poll looked up every crate on every pass (135 ms a second), the charge round every module on the boat, and charging and machine states every module not loaded on every round (300 ms a second). The crate poll keeps the inventory the scan found, the charge round keeps the module's object, and a module not found is not looked for again for 10 s.
- Fix: the human growth rack said "no water" in a guest's game while it grew at the host (user 2026-12-13): the mod kept every cable to a Lazarus module out of a guest's game (from upstream, for the backup dialog). Only the save room is kept out now. Not yet tried in the game; the pod in the rack is not sent yet.
- Fix: a human pod picked up was sent as welded onto its own screen, and the other game put the pod onto itself (user 2026-12-13). A weld of a thing onto a part of itself is neither sent nor taken.
- Fix: a guest did not see some ram sharks and rolling enemies, or saw a rolling enemy on the boat in open sea that the host did not have there (user 2026-12-12). A creature summoned as the host's copy gets its AI and physics a few frames after it appears, and switched off only at once these stayed on: the copy sank away from where it was placed and was gone after 20-25 s. A fresh copy is now switched off again for its first 5 s, and stays hidden until it is placed where the host's is. Not yet tried in the game.

- Fix: sailing through a storm, the host's game stuttered (user 2026-12-12): sending the battery and tank levels to the guests took up to 160 ms a tick, reading the machines' on/off up to 26 ms for one machine. The levels are now looked at for at most 3 ms a tick, the rest in the next tick, as the machines already were; both keep each module's object instead of looking it up by its path every round. The machine-state line now says how much of the slowest read was finding the object.

- Fix: a player who respawned at a friend riding an elevator stuck in the elevator's floor and could not get out (user 2026-12-12, report 20261212-212432). The friend rode down; in the respawning player's game the elevator had not moved and stood at the top, the player was put into the empty shaft at the friend's height, and when the friend's stop came the elevator there was put down onto the player. A respawn at a friend now waits while the friend goes up or down fast or an elevator near the friend moves or is put somewhere, until 2 s after, at most 20 s.

  Known, not fixed yet: the elevator's Down button pressed in one game did not start the ride in the others; the elevators met again only by the stop height being sent.
- Fix: a third player joining far away, at the Lazarus complex, made every game stutter between 20 and 60 frames for about half a minute (user 2026-12-12). Two things came together:

  - The host's game loaded the place around every guest far from it, all the time. It now does so only while that guest is at a boat it took (drove or claimed), the one case it was made for: a boat a guest sails off with must not stay behind in the host's world.
  - The joining guest's game read the many containers around it all in one tick, up to 440 ms. The containers are now looked at for at most 3 ms a tick, the rest in the next tick.

  The container sync now also logs what its parts cost (`crates parts`), like the power and prop syncs.
- Fix: the others did not see a player's flashlight. Several flashlights can hang on a character at once, all but one dark for good, and the mod watched a dark one. It now follows the one that is on. A head light counts by its class or a class it is made from saying "headlight" (the Nebula head light's class is "...Nebula_HeadLight_C"); not any worn thing with a spot light, which took the water jet for the lamp in a 0.3.31 test build.

  The others' lamps are now shown with a spot light made on that player's figure, as the worn equipment is. Until now a spot light was summoned through the game's console and looked for among all spot lights of the world afterwards; no log ever showed one on a figure, and a guest saw neither the lamp nor its light cone (user 2026-12-12). Not yet tried in the game.
- Fix: in multiplayer, ESC no longer pauses the world. The others play on, and a paused world stopped this game's boats and players meanwhile.
- Fix: a guest's hotbar was the host's (slots, order, macro slots), because the bar is kept in the world save. Each guest's own bar is now saved beside what it carries and put back when it joins, after its things. The first time, the bar stays as it is until the player changes it.
- Faster: another player's electric pistol cost up to 23 ms per line here, a stutter while they fired. Each player's beam is now drawn at most once per tick (the newest line), the ray components are kept instead of looked up again, and a ray that did not move is not rebuilt. A debug line every 5 s says what drawing cost. A beam material that does not load is no longer looked for again at every line (24 ms each).
- Faster: another player's montage (a rifle shot, a tool) was loaded the first time it played, 57 ms in one tick. The montages seen before are kept and loaded ahead, one per tick, from the start of a session.
- New: "Respawn" under Help, for a player stuck somewhere who cannot get out. After one question the character dies, and the death screen offers the usual respawn on the boat or at another player.
- In a world, "Remove" on the Friends page now also declines a friend request, as on the title screen; the separate "Decline" button made room for "Refresh".

## 0.3.28 — one state.json for this game's own values, start kit for new guests, names above players

Network protocol 0.5.3-mp8: 0.3.27 and this build do not play together, all players need 0.3.28 (new line kinds `boxpos`, for where the host's buoys are, and `same`, for a picked-up piece with an id of its own in every game, and a new last field on `cshape`).

- New: every other player's name stands above their head, turned toward you. It grows with the distance, so it stays readable from afar.

  The F6 dots never showed up in the players' games. The names are plain text in the world, so they are seen like the player, not through walls. F6 stays as it was.
- A guest who joins a host's world for the first time starts with the start kit again (head light and repair tool, as in singleplayer). Before, it started with nothing at all, while the host had a head light.

  The start kit is kept from the host's save where it is; a head light the save does not have is given.
- Slime blobs and other creatures that sleep until a player comes now go for guests too. A guest's copy of such a creature stayed asleep after the host's had woken, so on the guest's side it never moved or attacked.

  The host now says when a creature sent asleep has woken, and the guest makes its copy again, awake. A guest with an older build ignores the note.
- A guest who joins a world for the first time starts with full battery and health, and a guest keeps its own battery and health from then on. Before, it took over the host's values from the host's save every time.
- Things set down below deck or on the boat no longer fall through the hull. A chest the host built and carried into the hold fell through the floor wherever it was set down, and so did pallets a guest carried aboard. The game turns collision between a carried thing and the boat off and did not turn it back on.

  The mod now turns it back on whenever something is let go, in every player's game.
- Pieces another player dropped and picked up again a moment later are no longer "put down" in the host's game afterwards. Their copy was already gone; the mod still tried to lay it on the ground or weld it to the boat, about once a second.
- With the pause menu open on a moving boat, a player stays where they stood on it. The host saved on a boat a guest steered, stood still while the boat sailed off and was in the sea when the menu closed: the mod only carried a player who stood perfectly still, and the host had still been walking along.
- No more two mooring lines in one quay socket. When the host and a guest moored with the same boat socket within a second, each game kept its own line and copied the other's into the quay socket beside it, with the boat end lying loose on the ground. A mooring line copy now goes into no socket that already holds another line here (other sockets, such as a distributor's input, take many cables), and one that is not in both sockets after 5 s is removed (only here: the other player keeps their line).
- No more cables stretched from a station all the way to the boat. A player who had just joined and stood among cables sent their loose ends as held in their hand, and the other games had those ends follow that player out to sea. In the first 30 seconds in the world a nearby end no longer counts as held, and an end never follows a player more than 150 m from where its other end is plugged in.
- The boat no longer leans to starboard at half speed after someone joins. Each joining game reported the welds of the boxes on the boat, and the host welded the 20 player boxes into the hull once more (17 instead of 32 km/h until the next load). A box already fastened there is now left as it is.
- The boat no longer stops at full throttle when the host opens the menu. The host's character, held on its spot on the boat while the menu is open, stood a frame behind the hull, and the boat ran into it every frame (34 to 0 km/h in 10 s). The held character has no collision until the menu closes.
- Single-use batteries and diesel cans lying at a station load with an id of their own in every game. One a player picked up and set down was missing for the others, and cables plugged into it never reached them. Picking one up now sends its kind and place, and every other game links its own piece at that spot to it.
- Power from a guest's wind turbines or solar panels reaches the host again. A distributor or station input takes many cables, but copies of cables plugged into one that already held a cable were refused, so they looked plugged in and carried no power.
- Bug reports: when the boat is jolted, the creatures within 40 m of the hull are written down too (a ram shark nobody saw is the likeliest cause of a sudden stop at sea).
- A guest whose kept place turns out to be open sea is no longer left swimming. After the host's game crashed at sea and the host loaded its save at the last station, a guest started 1 km out where the boat had been, and was put there again after the world was fetched anew. After falling through three times the guest is now put back beside the host, and that place is kept.
- A fastened cable on the boat no longer glitches while the boat is under way. Its shape went to the other players in world points: on a moving boat it had moved on by every send, went again every 3 s, and was written where the sender's hull had been a moment before, away from its sockets, so the cable whipped back each time. Cables on the boat now send their points relative to the hull, and each game puts them on its own hull.
- Buoys lie in the same place for everyone. They float with physics in every game, and the boat of the player at the wheel pushed them away in that game only: a buoy two players stood on was not there for the third. The host now sends where its buoys are when one moved, and all of them every 10 s; a guest's copy 3 m or more away is put there.
- The host gets their things back when a world loads with far fewer than the mod's copy. The copy was put back only when the player loaded with nothing at all, but the game gives the photo drone on its own: a host loaded without lamp and pistol was left so and the copy written over 20 s later. Now a quarter or less of the copy's carried things is enough, and the copy as it was at each load is kept in `host_inventory_<slot>.txt.load.bak` until the next load.
- Pieces that were knocked about after they came to rest are sent again. Recycler output lay scattered on the host's floor while the guests saw it stacked in the air where it had first come to rest: only the game that let it fall moved it later, by physics, and nobody was told. That game now looks at such a piece for 10 minutes and sends its new place once it lies still somewhere else.
- Output of a machine on the boat no longer hangs in the machine's outlet. The game that lets it fall took a moment of standing still in the outlet as its rest, and it was fastened there in every game. It is now pushed out of the outlet first.
- Taking over a boat right after it loaded no longer logs an error.
- Egg sacks a guest destroyed stay destroyed after loading the world again. The host's game took them away without the game's own destruction, so the save never knew and every one hung there again.

  The host's sack now goes through the game's own destruction.
- With debug output on, every game logs a built module coming off the boat. A wind turbine and a power distributor on the roof were gone in the steering guest's game until it joined again, and no log showed why.
- Every player's game logs it when its own player moves more than 5 m from one frame to the next, with the movement mode, the boat below and whether the mod moved it. A guest standing high on the boat was suddenly 17 m away and falling into the sea, and no log showed why.
- With debug output on, a player's game logs the damage it takes, so a report shows whether a creature attacked at all.
- With "Skills: separate", guests can build the start equipment again (dismantle tool, head light, repair tool, crowbar, cables). A guest started with no skill at all, not even the start skills every new player has, and the mod took their items out of its build menu.

  The start skills now stay with every guest, and their items never leave the build menu. A guest who lost them gets them back at the next join.
- Probably fixed: the guests' games crashed a moment after their first join into a new world. Right before, the mod emptied the guest's inventory, which destroyed the head light it was wearing. With nothing saved yet the worn head light now stays on.
- This game's own values are kept in one file, `io\main\state.json`, with English names, instead of a small file each: the player name (`playerName`), the last address for "Join by IP" (`lastJoinAddress`), the log language (`logLanguage`), the host settings (`hostSettings`, e.g. `maxPlayers`, `zoneRangeMeters`, `respawnRangeMeters`), the friend list (`friends`, each with `name` and `state`: friend, requested, incoming, declined, removed), a guest's last place and own progression per host world (`guestPositions`, `guestProgression`) and the puppets kept for a hot reload (`puppets`).

  The old files (`spelarnamn.txt`, `senaste_ip.txt`, `loggsprak.txt`, `vardinstallningar.txt`, `vanner.txt`, `plats_*.txt`, `progression_*.txt`, `puppet.txt`) are taken over at the first start and removed. A `state.json` that cannot be read is kept aside as `state.json.bad`.

  The lines to and from coopnet, `steam_appid.txt` and the inventories stay files of their own.
- The inventory files have English names: `host_inventory_<world>.txt` (was `spelare_<world>.txt`, with its `.bak`) and `guest_inventory_<key>.txt` (was `inv_<key>.txt`; the lines that could not be put back go to `.missing.txt`, was `.saknas.txt`).

  coopnet renames the old ones at its start, also those of worlds not played for a while.

## 0.3.27 — Multiplayer window, more anonymous bug reports

Network protocol 0.5.2-mp8: 0.3.26 and this build do not play together, all players need 0.3.27 (the host's settings carry the new respawn range).

- New: one "Multiplayer" window, in the pause menu and on the title screen, takes the place of the menus' long pages of buttons.

  It is built from the game's own widgets, like its Options: tabs on top, a list on the left, a description of what the pointer is on at the right, the buttons for the selected row at the bottom.

  One click selects a row; what cannot be undone (kick, overwrite, load, delete, remove a friend) asks once, with Yes and Cancel. Esc or "Close" closes it.
- In a world the tabs are Players (ping, connection, distance and zone of each player; the host can kick), Save/Load (host: save into a slot, load, start a new world in an empty slot, delete a slot or autosave that is not being played), Friends, Settings (the host's settings; guests see them only) and Help (free a stuck boat, report a bug).
- On the title screen the tabs are Join (friends who host, hosts on the local network, and notes such as an update, the host's mods or an invite; "Join by IP" for a host not in the list), Host (the ten slots, autosaves, worlds with a name of their own and singleplayer saves; the buttons follow the selection: host online or on LAN, new world, move to a slot, rename, take a singleplayer save over into a slot, delete), Friends, Settings (debug output and your values for the next session you host) and Help (report a bug or the last crash, the version).

  A join that ends without getting in (no answer, server full) opens the window again with the reason under Notes.
- Friends: requests, your friends and what they are doing, and Steam friends who run the mod but are not in your list yet; one of those is added with "Add as friend", without an invite code.

  In a world the host invites an online friend into the session over Steam; on the title screen you join a friend who hosts.
- The player limit is a slider. The respawn range is now a host setting of its own, "Respawn range": 150, 300 (default), 500, 1000 or 2000 m; the zone range no longer decides it.
- "Respawn at the nearest backup station" takes the nearest station on land again: the one on the boat counted too and was taken also before the boat had ever been reached. The shorter button texts on the death screen fit their buttons.
- Saving into a slot always asks once, also into the slot being played or an empty one; saving into another slot moves the world there.
- coopnet no longer reads the keyboard. The bug report box takes what the game itself types into it, as in the game's own feedback dialog; typed letters no longer came twice.
- The window closes before the game leaves its world (load, new world, host lost): left open, it crashed the game while loading.
- A headless server started with `-coopHost` on a machine without Steam (for example under wine) now hosts on the LAN. Before, it hosted over Steam, reached nobody and never opened UDP 47020, so "Join by IP" found no one.
- Bug reports no longer carry the Windows account name or the computer name anywhere.

  Before, only profile paths (`C:\Users\<name>`) were cleaned; the account name could still stand in other lines, and many use their real name for it. Now both are replaced wherever they appear (as `<user>` and `<pc>`), also in profile paths without a drive letter and in the game's crash files.

## 0.3.26 — players far apart: zones, guests start where they left, shared loose loot, backup station respawn, free a stuck boat

The first release since 0.3.1: it also brings everything listed below under 0.3.2 to 0.3.25, which were never released on their own (upstream 0.2.32 to 0.2.47 for 8 players, and the fixes from two full reviews).

Network protocol 0.5.1-mp8 (0.3.1 had 0.5-mp8): 0.3.1 and this build do not play together, all players need 0.3.26. It has one new line kind over 0.3.21 to 0.3.25 (`zone`, the host's word on the zones below).

- New: zones for players far apart. The players are split into zones: the host leads everyone within the zone range of it; a player farther off leads a zone of its own, and every other player near it joins that zone.

  Inside a zone everything runs in the leader's game as it would with the host there. A leader stays leader while it leads; one that comes back near the host (or near another leader) gives its zone up. The log says "zones" on the host and "following player"/"leading the zone" in each game.
- The zone range is a new host setting in the pause menu, "Zone range": 150, 200, 300 (default), 500 or 1000 m.

  Joining a zone needs two thirds of it, so a player at the edge does not go back and forth. The same range is used for the backup station respawn below.
- Players far from the host have creatures again, shared among those in the same zone.

  Creatures, swarms, egg sacks and floating loot come from one game and are copied to the others, and that was always the host's, which has nothing loaded far away from it: a guest who sailed off met no creature at all, and a broken egg sack let out no swarm. Now they come from the zone leader's game.
- A guest now starts where it last stood instead of always next to the host.

  Its game keeps the place every few seconds (and when leaving) in a file per host and world on its own computer, and puts it back there once the world has loaded, behind the loading view.

  Last on a boat, it is put back on that boat at the same place on deck, wherever the boat lies now; a boat far from the host is not loaded where the guest starts, so the guest first goes to where the boat lay and is set on its deck once it has loaded (a guest started next to the host had no way back to a boat 2 km away). With no place kept yet it starts next to the host as before.

  The guest's place goes out to the others, and its loading view goes, only once it has been put back: before, the others saw it beside the host for some seconds and then jump away. If the ground there has not loaded yet and the guest falls through, it is put back on the spot up to three times
- The first throw of a piece is seen by the others again.

  The game renames a piece when it gives it a save id, often while you hold it; the mod looked for it under the old name when you let go, took it for gone and sent nothing, so a throw was only seen from the second or third time on.
- A shared piece the game loads again somewhere else (after you went away and came back, as with a robot left in a cave) is put back where it last came to rest.
- Pieces that lay frozen after loading a save are usable again.

  While the mod waits for the other game it holds a dropped or copied piece without physics; the game saved some of them that way, and after loading they were only a picture: nobody could grab them, take them apart or bump into them (a robot in front of the recycler).

  The host now replaces such a piece: dropped or copied during play, loaded frozen and lying still near a player for 30 seconds, it is removed and made anew at its place, for everyone. Stacks and pieces with their own state (wear, charge) are left as they are; the level's own props and anything on a boat too.
- No more stutter for a player left behind when another sails the boat away.

  Cables on a boat that is not loaded here were looked for under twenty level numbers on every retry, about 0.2 s each time; the other numbers are now looked up again only every 10 seconds, a few at a time.
- A boat a guest sailed far from the host is saved where the guest left it.

  The host's game, which holds the save, had nothing loaded far from the host: the boat stayed in its world where it went out of the host's reach, was saved there, and after a restart it stood far from where the guest had moored it (and the guest started beside the host).

  The host's game now also loads the world around every guest that leads a zone of its own (see zones above), so it keeps such a boat moving with the guest. This costs the host the memory and CPU of that place while the guest is far.
- A guest far from the host can empty containers out there again, and a looted buoy sinks.

  The host's game, which keeps the contents of every container, had the place not loaded, and the guest's game took back every item it took: the buoy never emptied. A guest leading a zone of its own now keeps such a change (it reaches the host's save once the host's game has the place loaded, see above).
- New first button on the death screen: "Respawn at the nearest backup station" (the game's save point), in front of the station nearest to where you died, within 300 m (the host's zone distance, see below).

  A player who stayed behind while another sailed the boat away had only the boat, the start of the world or a far friend to go back to. Without a station within 300 m the button is not there.
- Respawning on the boat finds the boat a guest sailed off with.

  The death screen offered only "where the world started" or "at a friend" when the game's main boat marker did not find the boat; it now takes the boat the player last stood on, or else the nearest boat.
- No more lag for a player far from the boat after a restart.

  Power changes that could not be applied here (cables, switches on a boat not loaded) were looked up again every few seconds, each lookup of an object that is not there costing about 8 ms: over a third of every second. A change that keeps missing is now tried less and less often, up to once a minute.
- How many autosaves are kept is now a host setting in the pause menu, "Autosaves kept": 3, 5 (default, as before), 10, 20 or 50, of all worlds together. Older ones go, with the game's backups of them.
- coopnet ends sooner after the game: it looked every 3 seconds whether the game had closed, and Steam showed the game as running meanwhile. Now every half second; the log says how long its cleanup took.
- Less lag for a guest far from the host's base.

  Every switch or machine state the host sent for a thing not loaded at the guest started its retry wait over, so the guest looked them all up again and again (up to 125 ms a second). The wait is now kept, the lookups take at most 4 ms a tick, and after moving 200 m everything is tried soon again.
- In a zone of its own the guest's game decides again, as the host would.

  Since the host's game also loads the world around a far zone's leader (so the boat there is saved where it lies), it acted there as host. Now the leader of the zone decides about what lies in it (the next four points).
- A boat nobody has driven belongs to the leader of the zone it lies in. The host's game moved a far guest's boat from afar, and the guest lagged on it.
- Crates and loose things in a far zone stay where the guest put them. The host's game simulated them, and the crates welded on the guest's boat fell into the water.
- Loot in a far zone is no longer sent twice. The host's game sent what it found there as new, and its own trash areas there spawned more; it now leaves both to the zone's leader.
- An unclaimed machine (recycler, fabricator) runs only in the game of the zone it stands in; before, the host's game ran a far guest's machines too.
- A guest who jumps down soon after being put back at its last place is no longer put back again. The watch for a floor that has not loaded yet now ends once the guest stands at the place.
- The backup station a player can come back to after death is looked for within the zone distance of the host settings, the same one value as for zones (300 m unless the host set another).
- A guest whose world has a boat in the wrong place fetches the world again.

  The world a guest plays is the host's save from when it joined; a boat the host had since brought home from far out at sea stayed out there in the guest's world, the game loads a boat only near where it lies, so the boat lines moved nothing and the guest saw the host stand in the air.

  When a boat the others send stays close by for 20 seconds but is not in the guest's world, the guest goes through the title screen and joins again (the host saves first), at most once in 10 minutes. The log says "world behind".
- F6 and the players' dots also work for a guest whose boat was not loaded when the others' characters were made: the dot is made from the main boat's marker, and without it there was no dot for good. It is now tried again every 10 seconds.
- No glowing streaks where swarm creatures were.

  A player who came to lead a zone of its own kept the copies of the host's swarm creatures it had seen; nobody moved them any more and they stood in the air as glowing streaks. They now go when the player takes the lead.
- The fabricator on a boat far from the host hands out what it makes again.

  A machine nobody started from the menu (a fabricator making the parts for a blueprint by itself) counted as the host's, so a guest far away had every finished part thrown away by its own game, waiting for the host's game, which had not even loaded the boat. Such a machine now runs in the game of the zone's leader (above).
- Loose loot lying about (crates, scrap, robot bodies) is now the same piece for everyone.

  The game lays such loot out as an area loads, in every player's game on its own, with no common id: carried by one player it was seen by nobody, grabbing it made a second piece next to the others' own, and a piece one player picked up or recycled stayed with the others ("double loot").

  Now a piece that is grabbed is announced with its item and place, and every other game takes its own piece of that item lying there (within 2 m) instead of making a copy; the host's new world loot does the same within 1 m. A piece you held and then picked up, recycled or broke also sends its item and place when the others may not know it, and they remove their own piece there (within 1 m).

  Only pieces you held: the game removes loose loot by itself too, many pieces a second, and in a first test build those removals took the host's real pieces away. Only pieces no other game knows yet are taken, never a copy of someone's drop or the piece in your hand; with several of the same item, the nearest.

  All players need this build; a piece that already exists twice stays twice
- Fixed in 0.3.24 to 0.3.25: for a player who did not drive, the boat stopped following the driver about ten seconds after it started moving, with an error every frame in the log ("boat follow error … jumpAt").

  A diagnostic counter reset every ten seconds dropped two values the boat placement needs
- New pause menu row for everyone, "Free a stuck boat": for a boat wedged somewhere (for example the bow under a quay railing) that throttle and rudder no longer get out.

  Click it twice within 4 seconds while at the boat's helm: the boat is lifted 2 m, set 5 m back against its bow, levelled and stopped, and drops back into the water.

  Only the driver's game moves it, the others see it follow. The row says when you are not at a helm. The log notes where the boat was and where it went

## 0.3.25 (released with 0.3.26) — fixes from a second review

Fixes from a second review of the 8-player code (one commit each, "Fix review <id>"). Same network protocol version as 0.3.21 to 0.3.24 (0.5.1-mp8) and no new line kinds: 0.3.24 and 0.3.25 can play together, but the same build for everyone is still best.

coopnet:
- H2 The save guard copies a singleplayer file only once it holds still; if the game keeps writing it at session start, the session is refused instead of a half-written copy being put back later
- L2 A save or slot removed while the list is read no longer stops coopnet
- L3 A failed clipboard read no longer stops coopnet
- L5 Hosting or joining another session drops a half-received world from the old one

World and items:
- H3 A new loose item that gets the address of a removed one is no longer sent under the removed item's id
- H4 The copy of another player's drop waits up to 2 s for its save id before it is bound (no more doubled drops)
- M4 The boat no longer counts as moored in a new world because the old one was
- M10 The join and leave notes come back after a world change when one failed to show

Power, machines and sync:
- M5 A cable direction waiting for its cable is dropped at a world change
- M6 A creature whose data could not be read is sent on the next scan instead of never
- M7 A weather volume whose line fails stays listed, so guests keep their copy
- M8 A parked machine line from a player who has left is dropped
- L7 The cable refund without a readable length no longer counts the whole stock when the body is missing
- L8 The cable hold state is forgotten at a world change
- L10 A quest step that failed in the game is not marked as done
- L11 An inventory file that could not be written is tried again at once
- L12 An egg sack hook that failed to register is tried again (up to 3 times)

## 0.3.24 (released with 0.3.26) — upstream 0.2.42 to 0.2.47

Takes in upstream 0.2.42 to 0.2.47 for up to 8 players.

Same network protocol version as 0.3.21 to 0.3.23 (0.5.1-mp8), with new line kinds for the mod sync (`modman`, `modhash`, `modget`, `modok`, `modno`, `modrestart`, and coopnet's own `modpack`) and a place on the `gone` line of dismantled junk: every player needs 0.3.24, and the mod and coopnet must come from the same build.

For up to 8 players:
- Mod sync: the host asks each guest on its own when it joins, and only that guest's world waits for its answer (at most 60 s without one).

  One guest declining, downloading or not answering holds up nobody else; a guest that said yes is not asked again when it follows the host to another world.

  The pack is made for the guest who asked and sent only to it (several can download at once, and a world going to another player is not touched). A guest takes the question only from the host, the host each answer only from the guest who gave it
- Autosave interval: upstream's new Multiplayer options page is not taken over. The host already picks the interval under Host settings in the Esc menu, and it goes to every guest, also to one who joins later.

  Taken from upstream: a guest's own save, when the host's word that it saved does not come, follows the host's interval, and the game's own autosave waits accordingly
- Dismantled junk: the line goes to every player, each takes its own piece at that place, and the same piece told again by another player takes nothing more
- Cable refunds: the rest of the cable's length goes to the player who removed it, and only where the cable is still unplugged the old way; with its consumed count readable (audit #34) the whole cable goes to that player as before
- Cables held still when a boat jumps, the other players' draw and holster sounds and the report box keys act in each player's own game, for every other player
- Without Steam only LAN hosting and joining are offered; a Steam host or join request starts no session

Kept from our side where both fixed the same: the game watched through its process handle (audit #9), a broken guard manifest (#10), the file sender's queues, the level name read once per tick, the chest socket placed by the body mesh (#30), the puppets' animation fields set only when they change (#50), the hook retry timer and the buffered log file.

Upstream:

- Junk taken apart with the dismantle tool is gone for the other player too, and cannot be taken apart twice for the same materials
- No more fan of stiff cables from a socket when a cable is laid while the other player has the Esc menu or bug report open
- The other player's draw and holster sounds no longer play as your own
- In the bug report box, Backspace and P no longer close the Esc menu; Escape still does
- When the other player queues at the fabricator, the materials it takes from the boat's storage are put back again; one unreadable entry in the fabricator's inventory list used to hide everything behind it (Vxlancity)
- A built piece whose mount is gone is placed at its world position instead of going missing (Vxlancity)
- Dropping junk, standing at the wheel and the other player's power level no longer leave errors in the log, and the power level keeps updating while you drive the boat (Vxlancity)
- New: when the host has mods a guest lacks, the Multiplayer menu asks first (which mods, how many MB, DLLs named), and on yes they are sent, installed with a backup and the game offers a restart (Vxlancity)
- The player who removes a cable through another player's copy gets the whole length back, not a stub (Vxlancity)
- An item whose save id matched one of the host's removed items could not be thrown or moved (Vxlancity)
- The cables on deck no longer fly about when the boat docks or jumps at a quest change (Vxlancity)
- The save guard no longer resets the game's account save, so scanned items and other account progress made in multiplayer stay
- The cable socket on the other player sits on the chest again
- Builds snapped to the grid on the boat stand straight for the other players too
- More logging when a placed module is not sent to the others
- New: when Steam is not running, the mod keeps working over LAN: the menu offers LAN hosting, the LAN list and join by IP
- Less work every tick: the log file stays open, the boat no longer logs every tick while driving, the level name and class lookups are read once (Vxlancity)
- Positions and pings are handled before the other message types (Vxlancity)
- Faster world transfer, and the game watcher no longer starts a process every 3 seconds (Vxlancity)
- A message with an empty field in the middle lost every field after it (Vxlancity)
- coopnet no longer crashes at start on a broken save-guard file or a hand-copied install (Vxlancity)
- When the host's world loaded with an empty backpack (for example after dying), the mod did not put the things back, because it counted the build menu's items as the player's. Backpack, weapons and gear now come back from the mod's copy

## 0.3.23 (released with 0.3.26) — upstream 0.2.40 and 0.2.41, and fixes from a full review of the 8-player code

Takes in upstream 0.2.40 and 0.2.41 for up to 8 players and fixes the problems a full review of the project found (one commit each, "Fix audit #N").

Same network protocol version as 0.3.21 and 0.3.22 (0.5.1-mp8), with three new line kinds (mod bridge, save cut, material receipt) and extra fields on some lines: every player needs 0.3.23, and the mod and coopnet must come from the same build.

Fixes, in the order of the review (most serious first). Numbers are the review numbers in the commit titles ("Fix audit #N"):

Serious:
- #1 Containers the host has not loaded: a guest's change there is undone at once instead of being lost or doubled later
- #2 A cancelled blueprint is no longer reported as built when another module stands nearby (no more duplicated modules)
- #3 A player who joins while another player's world is still being sent no longer replays events that are already in their save (new line kind `savecut`; this also covers dropped items, review #39)
- #4 Cables from the save are handed back by the game that really kept them, also with 3 or more players
- #5 Switches, machines, sockets and cables changed far away from a player are applied once that player loads them

coopnet (the network helper):
- #6 A player name with an odd character no longer stops coopnet
- #7 Only the save name is sent, so a profile path with non-ASCII characters works
- #8 A guest whose game closes says goodbye to the host
- #9 The game is watched through its process handle instead of `tasklist` (no stutter every 3 s)
- #10 A file held by another program or a broken guard manifest no longer stops the guard
- #11 The key reader only reads while the game is in front
- #12 Bug reports no longer contain the Windows user name when it has a space, and crash dumps are no longer uploaded (they stay on the computer)
- #13 One malformed packet can no longer stop coopnet
- #14 A failed Steam session ends the join cleanly instead of losing lines
- #15 A world file the guest cannot take ends the join with an error instead of a guest waiting for ever

Building:
- #16 A player who joins later knows other players' blueprints under the right key
- #17 A blueprint that is out of reach of the player is parked instead of being reported as gone
- #54 Material handed over for building is confirmed and given back when it was not taken (new line kind `gotmat`)

Inventory:
- #18 A guest's inventory is written when they leave, not only every 20 s
- #19 A restore that failed no longer writes over the inventory file
- #20 Things that could not be put back are kept and tried again
- #21 The old world's inventory is no longer stored under the new world's key (this also covers review #23)
- #22 After the host changes, a third player finds their things in another guest's copy of the world
- #28 Items put into another player's full backpack go back to the giver

Joining and sessions:
- #24 A join ends the open session first and is refused while a world loads
- #25 A slow or lost receiver no longer holds up later joins

Kept in step with several players:
- #26 Machine ownership is settled by the host
- #27 Copies of tamed creatures the host no longer lists are let go
- #30 The character puppet's chest socket, lamp and backpack box follow the body
- #33 Fuel levels no longer compare against an outdated value
- #34 Cables given away hand over their own consumed count
- #35 The right cable copy is taken over after a spawn
- #36 Only live cable sends mark a cable, not the join snapshot
- #37 Progress from the old world is no longer mixed into a new world
- #38 Stuck pieces of the old world are forgotten when the world changes
- #40 Pieces that were destroyed are no longer touched
- #41 Two players taking the same piece: the lower slot wins, and an inventory pick beats a hand pick
- #42 Swarms are no longer read after they are gone
- #43 Weather volumes are no longer removed when their list arrives before their line
- #53 Boat anchors follow the moored state at take-over
- #56 Elevator stops are sent by every player; the lowest slot counts
- #59, #60 Key lines from other players are ignored
- #62 A switch pressed right after another player's change is no longer lost
- #63 Shared experience gains of several players add up instead of only the largest counting
- #67 A quest is completed only once
- #69 Swarm edits come only from the host

Logging and diagnosis:
- #32 Errors in the per-frame path are logged once every few seconds instead of every frame
- #50 Character puppets keep their state between frames (fewer game calls, no double hook)
- #61 F6 no longer runs the marker diagnosis that read game properties live
- #65 The container poll does the cheap check first
- #66 "Not here" is a debug line instead of an error, and its notes are cleaned up
- #70 Errors in the vehicle, lever and egg sack send paths are logged instead of swallowed

Updater, reports and release:
- #44 The release build runs the Lua tests
- #45 Bug reports are built one at a time
- #46 The updater checks the installer again right before starting it
- #49 The protocol check fails closed, and the update lock checks release tags

Tests only (no change in the game):
- #29 other players' backpacks, #31 leaving a session, #47 session state changes, #48 and #51 character puppets, #52 boat, vehicles, weather and ocean, #55 building, #57 dropped items and death, #58 the loading buffer (moved to `inbox.lua`), #64 `props.lua` with several players, #68 quests, mods, creatures, swarms and progress, #71 bug report upload
- 1262 offline tests in all (744 before)

Upstream:

- A guest who rejoins keeps what they wear: weapons, grenades, injectors, headlight and backpack are put back on in the same holster and equipment slots, with their wear and attachments (before, they were laid on the ground behind the loading screen and often lost).

  A full backpack still lays them down as before
- New: a small bridge for other UE4SS mods (`Scripts/mods.lua`).

  A mod appends a line to `io/<game>/mods_out.txt` and every other player's game gets it in `mods_in.txt`, with object ids (`#<save id>`) translated to that game's ids; `mods_role.txt` says whether this game is the host or a guest. With several players a line goes to all of them.

  The first user is the RemoteSwitch mod (remote switch for junction boxes on the boat), still in testing

## 0.3.22 (released with 0.3.26) — upstream 0.2.36 to 0.2.39: players as real characters, smoother movement

Takes in upstream 0.2.36 to 0.2.39 for up to 8 players. Same network protocol as 0.3.21 (0.5.1-mp8): every player needs 0.3.22 or 0.3.21.

- Every other player is a player character of its own instead of a mesh puppet: walking, sprinting, crouching, falling, swimming, diving, ladders, crafting and death use the game's own animation; crowbar and fist swings and the scanner play on the upper body while the legs keep walking.

  These characters are never saved, take no damage and are rebuilt if one breaks
- They cost more CPU than the old puppets, and with up to seven other players more than in a game for two.

  If you lose FPS, put an empty file named `gammal_docka.txt` in `Mods\CoopSync\io` and restart the game to get the old puppets back, and tell us the difference
- The other players no longer jerk or stop for a frame now and then when the frame rate is uneven; past their newest position they slow down instead of running straight on, so there is no small step back after a sharp turn
- Their sprint animation plays at a rate that follows their speed, so the legs match the ground (old puppets)
- Carried crates, sharks and other creatures move smoothly with uneven frame rate (positions are stamped and shown with the frame's time)
- A dead creature lies in the same place for everyone; before, it lay where each player's copy died, up to 20 m apart
- Crates dropped on a moored boat are welded into the boat as the game does it, instead of only being attached
- The boat's speed is measured with the frame's time: logs no longer show false jolts for a boat gliding at speed
- Bug reports sent after a restart include the previous run's logs; only the 2 newest crash dumps are kept
- Linux README: the in-game updater works under Proton

## 0.3.21 (released with 0.3.26) — upstream 0.2.33 to 0.2.35: quests, engines, anchors, machine output

Takes in upstream 0.2.33, 0.2.34 and 0.2.35 for up to 8 players. The network protocol changes (0.5.1-mp8): every player needs 0.3.21.

- Quests: a quest step done by any player counts for everyone, so a quest finishes when the steps are done between you; a quest finished by one player is finished for all, and no longer starts over after the next load.

  Quest changes are written to the log for bug reports
- Engines: one press of an engine switch turns the engine on or off the same way for everyone
- A boat saved moored with the anchor down keeps the anchor down when the world loads, and a boat saved with the throttle forward no longer lifts its anchors on load
- Loose pieces frozen inside the boat that held it in place are found and freed automatically, also in existing saves
- Recycler output on a boat another player drives appears only once it has landed, in the same spot for everyone
- A guest keeps their inventory when joining the same host another way (Steam or LAN): it is also kept by the host's name and world
- Every guest keeps a copy of the host's world, saved each time the host saves, so another player can host it later and each keeps their own character and things
- The bug report text box takes typing even when the game steals the keyboard focus (coopnet reads the keys while the box is open)
- Cable flow direction is rounded before it is sent
- Not taken over: upstream resets the boxes' pairings and cable states on the host whenever it sends the world to a joining player. With up to 8 players that would undo them for everyone already playing; each new guest gets fresh ids instead

## 0.3.2 (released with 0.3.26) — upstream 0.2.32: doors, elevators, egg sacks, cables

Takes in upstream 0.2.32 for up to 8 players. The network protocol changes: every player needs 0.3.2 (never released; its changes went out with 0.3.21).

- Doors: a door dragged open by hand now follows smoothly for the others, in both directions (every door is polled; the others glide to its position).

  With several players the rules stay: two players dragging one door at once, everyone follows the lower slot; two opening and closing it at once, the host settles what it ends as; a door not loaded yet in a game gets its state once it is
- Elevators: rides stop at the same height for everyone (the host sends where each one stopped), and the Stop button no longer stays pressed for the others
- Egg sacks that burst for the host now burst for every guest too
- Cables keep their shape for the others without being unplugged, and a cable another player holds follows their hand every frame, more smoothly
- Things the game unloads far away (over 30 m from a player, or more than 25 at once) are no longer removed for the others
- Bug reports: more details about the text box in the Esc menu, and a click beside the buttons gives the text box the focus again

## 0.3.1 — pick your singleplayer world when hosting

Works with game Update 7.0 (beta); the game now shows its own "mods detected" note on start, click OK. The network protocol is unchanged, so 0.3.0 and 0.3.1 play together.

- Host: an empty slot now offers "Use a singleplayer save…", which copies that save into the slot to play it with others (before, the import was hidden under "Other worlds…", which did not show while no other world existed)
- "Other worlds…" also shows when there are singleplayer saves to import
- F6 shows every other player's dot with name and distance, however far away; F6 again goes back to the dots within 300 m (README: Finding the others)
- A short note at the top of the screen when a player joins (once in the world, not while still loading it) or leaves ("Anna joined the game"), in the look of the game's save notice and in all languages; a guest arriving says nothing about those already there
- Host settings: clearer texts for "Kick after no response for" and "Modules paused after errors", in all languages
- Debug output separated properly: every log line of the mod is now either important (errors, warnings, players, worlds, saves, settings: always written) or debugging (marked `[debug]`).

  "Debug messages" switches only the debugging lines, in the UE4SS console and the log file alike, and the extra work done only for them. Off by default, for performance with many players. Also in the Multiplayer menu outside a session
- Log language: the mod's log lines (UE4SS console and `coopsync_*.log`) are written in Swedish, as before; a new row in the Multiplayer menu switches them to English, kept per game.

  The fixed text of every line and the words the mod puts into it are translated; names and errors from the game stay as they are; coopnet's own log (`coopnet.log`) follows the same switch
- The UE4SS text console showed å, ä, ö as broken characters; it now gets a, a, o (the log files keep the real letters). The README says how to turn on UE4SS's console, which UE4SS ships switched off
- Multiplayer menu on the title screen: no longer in capitals, like the pause menu, and the debug row is shorter, so the menu no longer grows wide
- A harmless "pcall-fel props.lua" line on loading a world is gone (a part without an owner yet is no error), and so is a "pcall-fel peerpower.lua" line when a guest is ready (the cable of a power socket was asked for a mesh it does not have)
- The most players per session (8) is set in one place, `Scripts/maxplayers.lua`; every Lua module and coopnet read it from there (before: a constant in coopnet and in lobby.lua, plus 8 written into a dozen modules).

  A test fails if the number turns up elsewhere again
- Host settings: "Skills and enhancements: shared / separate".

  Shared is the behaviour so far (one player's unlock takes everyone's points). Separate: level and experience stay shared, skills, enhancements and level-cap experience are each player's own, so players can specialise and split the skill tree; the build and craft recipes a skill unlocks are each player's own too, so another player's unlock cannot be built or crafted.

  A guest keeps its own skills per host and world on its computer (README: Host settings). A 0.3.0 host sends no such setting, which a 0.3.1 guest takes as shared
- Carrying loose loot the game spawned on its own (scraps, trash, tyres, crates lying about) was not seen by the others: such items have no save id yet, and the mod finds items only by that id.

  Grabbed, such an item now gets an id from the mod and goes to the others like a dropped item, so they see it carried, put down and picked up
- A guest's lights stayed off in a room next to a save room: the mod keeps a guest from powering the save room (that brought up the host's backup dialog in the guest's game) and took every room outlet within 15 m of a save room light for the save room's.

  Now only one within 7 m, so the host's cable to the next room's outlet reaches the guest
- Crash when an item carried in the hand was let go into the recycler: the game destroys the item, and a second later the mod still asked it where it was. Once the game had already freed it, that read freed memory and the game crashed (a guest throwing tyres into the recycler).

  The mod now looks the item up again by its name and lets it go if it is gone
- The other players' dots (name and distance through walls) no longer showed since game Update 7.0: the game's HUD now leaves out markers of the type "player", which the mod gave them.

  They now have the boat marker's type, and they no longer take their settings from the boat's marker (each was a second "boat" marker, with its name and dot unused)
- Host settings: "Silent autosave": every 2, 5, 10 (default) or 30 min, or off.

  Before, the host saved every 10 min with the game's save notice; now these saves show no notice. The game's own autosave is held back beyond the chosen interval during the session.

  A host without the setting (older 0.3.1 builds, 0.3.0) means every 10 min to a guest's page
- Host settings: "Autosave note" (on by default): a small "Saved" in the top right corner for 2.5 s once a silent autosave is written, in all languages
- Loose loot carried onto the boat by a guest hung in the air in the guest's game and stayed where it lay in the host's (a pallet from the quay): the game gave the item its own save id a moment after the mod had given it one, and from then on the guest's game named it by an id the host did not know.

  The mod now notices the new id and keeps sending the old name (also when the game renames the item itself as it gives the id)
- A shark at the host's boat was far away in a guest's game: the game renames a creature it gives a save id, the guest lost its copy of the shark about once a minute, made a new one and left the old one where it was.

  The copy is now found again under its new name
- The pause menu on a moving boat left the character behind while the boat sailed on, and put it back on deck once the menu closed; the character now stays on deck with the menu open
- The dismantle tool could take apart another player: the hidden battery in their chest (where the power cable plugs in) offered "Dismantle (Durapack)" and gave out its parts. It is now locked against dismantling
- Throwing a whole inventory onto a standing boat welded every pile into the hull within seconds; the boat rolled over and was flung away.

  After 6 welds into one boat within 10 s, further items are fastened to the boat without welding, as on a moving boat
- What a player drops or sets down on a boat they move is no longer also welded by the mod once it rests: the game welds it itself, and the mod only passes that on to the others.

  The mod still welds the other players' items, which the game never welds there
- A guest's "Wait" / "Quit" when the host is gone did nothing since game Update 7.0 (the guest played on): the game no longer reports which button of its dialog was clicked the way the mod listened for. The mod now tells the buttons by their labels
- Micro-stutter that set in after about ten minutes of play and never went away (every fourth frame 25-60 ms, in every game at once, often right after a busy moment such as the recycler running): the crash-crumb file `coopsync_*.crumb.log` could not be renamed when it reached 2 MB (a virus scanner holding it), and from then on the mod closed, renamed and reopened it for every single line it wrote.

  It now starts the file over in place when the rename fails
- Faster joins with several guests: the world went out at a fixed 150 KB/s to everyone once two guests were in (about 30 s per guest for a 3 MB world, whatever the host's upload).

  Now there is no fixed limit; transfers are slowed down only when the host's upload is actually full, measured by other players' game traffic starting to queue, and run free again once it clears.

  `--filerate` / `COOPNET_FILERATE` still sets a fixed cap if wanted. Over Steam, Steam's own cap of 256 KB/s per player is raised to 4 MB/s (Steam still measures what the line takes below that)
- Less network traffic (measured on a host's own session, 2026-12-03): weapon rays that stand still go out only with their header every 0.5 s instead of 10 times a second (21 % of the lines); swarm particles at rest and unchanged weather volumes are repeated only every 5 and 6 s (14 % and 6 %); a host with no guest writes no game lines at all (coopnet dropped them anyway)
- For testing: `bench\bots.py` starts headless guests (bots) that join a session hosted on the LAN, take the world, walk around the host and answer pings, so a host can try a full session alone (README: Test with bots)
- README: where multiplayer worlds are kept (`Saved\CoopWorlds` between sessions; `SaveGames\Coop` only exists during one)

## 0.3.0 — up to 8 players

Sessions can now hold a host and up to seven guests. Not yet tested in the game, neither with more than two players nor over Steam; every player needs this version (it does not talk to 0.2.x).

- Up to 8 players: the host gives each guest a slot and passes what one guest sends on to the others, so guests only ever connect to the host
- Every other player has their own puppet, name dot, animation, gear, backpack and power socket; a player who leaves is taken out of the world for everyone
- Several guests can join at the same time and share one save of the world; a guest joining while another is still receiving the world gets the next one instead of waiting for ever
- A full session says so instead of leaving the joining player waiting; LAN servers show how many players are in
- LAN and IP play: lost packets are sent again and arrive in order (before, a lost "door opened" stayed lost, most of all over a VPN)
- Less network overhead: lines to the same player travel together in one packet
- A player can no longer pass something off as coming from the host or from the mod's own helper, and only a guest takes a world file, only from its host
- The helper's log to the game no longer grows without end during long sessions
- Fixed: after a guest vanished while the world was being sent, the host's session could never end
- The player lists in the title and pause menus show each player's ping, marked when it lags; bug reports carry every player's ping
- Joining gives up after 30 s without an answer from the host and says so, instead of showing "Joining…" for ever
- Containers with several players: an item taken by two players at once is no longer doubled, and a change the host could not make (someone else was quicker) is undone in your backpack
- Bug reports after a hard crash name the last thing the mod was doing (a small crash trace file), and list which parts of the mod failed; a part that keeps failing is paused for a while instead of filling the log
- Pause menu, Players: each player's slot, ping, link state (ok, backed up, link lost) and time in the session
- Worlds that drift apart (blueprints, doors, machines) are noticed: "out of sync" in the player list, an optional hint row in the pause menu and a note in bug reports (detected, not repaired yet)
- Pause menu, Host settings: debug messages in the console, desync hints, kick at high ping or silence, max players for the next joins, and parts of the mod paused after errors with a Retry button; guests see the host's values read only
- The host can kick a player: click its row in the Players list twice; the kicked player is told so and cannot rejoin straight away
- Far-away creatures and vehicles are sent less often, and the others' movement is smoothed to fit each connection
- The host's world scans are spread out (one heavy scan per tick), so fewer stutters with many machines and containers
- A Steam invite that arrives while you are in a world is kept for two minutes: the pause menu shows it, and the title menu offers "Join <name>"
- Includes everything from 0.2.30 and 0.2.31 below

## 0.2.41 — 2026-12-07

Other UE4SS mods can now share their state between the two players through Caretakers Multiplayer. Still a beta for 2 players; feedback is very welcome.

- New: a small bridge for other mods (Scripts/mods.lua).

  A mod writes a line to a file and the other player's game gets it, with object ids translated to that game's ids. The first user is the RemoteSwitch mod (remote switch for junction boxes on the boat), still in testing.
- Nothing else changed in this version.

## 0.2.40 — 2026-12-06

Player 2 keeps what they wear when they rejoin: weapons, grenades, injectors, headlight and backpack are put back on, like for the host. Still a beta for 2 players; feedback is very welcome.

- When player 2 rejoined, the weapons, headlight and back unit they wore were laid on the ground behind the loading screen and were often lost. They are now worn again in the same holster and equipment slots, with their wear and attachments.

## 0.2.39 — 2026-12-06

The other player is now shown as a real player character, moved by the game's own animation: swings and the scanner show on the upper body while the legs keep walking. Still a beta for 2 players; feedback is very welcome.

- The other player is a second player character instead of a mesh puppet: walking, sprinting, crouching, falling, swimming, diving, ladders, crafting and death use the game's own animation
- Crowbar and fist swings and the scanner play on the upper body while the legs keep walking
- The new character is never saved, takes no damage and is rebuilt if it breaks
- It costs a little more CPU than the old puppet. If you lose FPS, put an empty file named `gammal_docka.txt` in `Mods\CoopSync\io` and restart the game to get the old puppet back, and tell us the difference
- Linux README: the in-game updater works under Proton

## 0.2.38 — 2026-12-06

The other player's sprint now keeps pace with the ground, the other player no longer runs on past the last position after a sharp turn, and the boat's speed is measured with the frame's time. Still a beta for 2 players; feedback is very welcome.

- The other player's sprint animation plays at a rate that follows their speed (the game's sprint speed is 690 cm/s), so the legs match the ground
- Past the newest position the other player slows down instead of running straight on, and a late position is eased in, so there is no small step back after a sharp turn
- The boat's speed and timestamps use the frame's time: logs no longer show false jolts for a boat gliding at speed

## 0.2.37 — 2026-12-06

The other player, carried crates and sharks now move smoothly even with uneven frame rate, and dead enemies lie in the same place for both. Still a beta for 2 players; feedback is very welcome.

- The other player no longer jerks or stops for a frame now and then when the frame rate is uneven
- A crate the other player carries glides smoothly
- Sharks and other enemies move smoothly for player 2
- A dead enemy lay where player 2's copy died, up to 20 m from the host's, and flickered between the two; it now lies in the same place for both

## 0.2.36 — 2026-12-06

Crates put down on a moored boat are now properly welded, and the boat moves smoothly for the player who follows even with uneven frame rate. Still a beta for 2 players; feedback is very welcome.

- Crates dropped on a moored boat were only attached, not welded into the boat; they are now welded as the game does it
- The boat no longer jerks slightly frame to frame for the player who follows when their frame rate is uneven
- Bug reports sent after a restart include the previous run's logs
- Only the 2 newest crash dumps are kept
- Nothing disappears for either player when the host loads another world while the other player holds a crate

## 0.2.35 — 2026-12-06

Quest steps now count for both players, the boat keeps its anchor down when a moored world loads, and the friend keeps their things after restarting or joining another way. Still a beta for 2 players; feedback is very welcome.

- Quest steps done by either player now count for both, so a quest finishes when the steps are done between you
- A boat saved moored with the anchor down keeps the anchor down when the world loads
- Moved and scrapped items sync again after the friend restarts the game and rejoins
- The friend keeps their inventory when joining another way (Steam or LAN)
- The bug report box takes typing even when the game steals keyboard focus
- The friend keeps a copy of the host's world, so you can swap who hosts and each keeps their own character and things
- Cable flow direction is rounded before it is sent between the games

## 0.2.34 — 2026-12-05

Fixes boats that stayed stuck with full throttle, and machine output on a boat the other player drives no longer hangs frozen at the outlet. Still a beta for 2 players; feedback is very welcome.

- Loose pieces frozen inside the boat that held it in place are found and freed automatically, also in existing saves.
- Recycler output on a boat the other player drives now appears only once it has landed, in the same spot for both players. Picked up by the other player first, it never shows.
- The bug report text box takes the keyboard focus back while the report page is open, and logs more for the next report.

## 0.2.33 — 2026-12-05

Fixes boats that would not drive because the engines ended up on for one player and off for the other, and quests now count for both players. Still a beta for 2 players; feedback is very welcome.

- Engines: one press of an engine switch now turns the engine on or off the same way for both players (it could end up off for one of them until both flipped it)
- Quests: a quest finished by one player is now finished for the other too, so it no longer starts over after the next load
- Quests are written to the log, so bug reports show what happened to them

## 0.2.32 — 2026-12-05

Doors, elevators, egg sacks and cables now match much better between the two players. Still a beta for 2 players; feedback is very welcome.

- Doors: a door dragged open by hand now follows smoothly for the other player, in both directions
- Elevators: rides stop at the same height for both players, and the Stop button no longer stays pressed for the other player
- Egg sacks that burst for the host now burst for the second player too
- Cables keep their shape for the other player without being unplugged, and a cable the other player holds follows their hand more smoothly
- Things the game unloads far away are no longer removed for the other player
- Bug reports: more details about the text box in the Esc menu

## 0.2.31 — 2026-12-02

Fixes the boat jerking and tipping over when something is dropped on the deck while driving, and bug reports from the game now tell us much more. Still a beta for 2 players; feedback is very welcome.

- Boat: items dropped on the deck while the boat is moving are fastened to it instead of being welded into the hull, which could make the boat jerk and tip over (thanks Zanek31 for the report and screenshot)
- Bug reports: the header now shows Steam or LAN, fps, ping between the players, window mode and whether a controller is plugged in
- Bug reports: both games write down the boat's tilt, speed, anchors and mooring, where each player is and what they did in the last 30 seconds when a report is sent

## 0.2.30 — 2026-12-02

Linux support (experimental) with a new AppImage launcher by WeslieDE, sharks no longer wait at the boat when a world loads, and vehicle damage is shared. Still a beta for 2 players; feedback is very welcome.

- Linux (Steam + Proton, experimental): new `Caretakers-Multiplayer-Setup-x.y.z.AppImage` launcher by WeslieDE that installs, updates and starts the mod
- The in-game update button now also works on Linux
- Bug reports now show whether they come from Windows or Linux
- Sharks no longer circle the boat every time a world is loaded
- Vehicle damage (gyrocopter and others) is the same for both players

## 0.2.29 — 2026-12-01

Fixes a crash when the other player took out a tool, and syncs machines, cable flow and night egg sacks. Still a beta for 2 players; feedback is very welcome.

- Fixed a crash ("Loading is stuck, flush will never finish") that could hit either player when the other one took out a tool such as the repair or dismantle tool.
- Turning machines on or off (fabricator, recycler, generator, pump, motor) now shows for both players.
- Fuel and power flowing through cables now shows for both players, not only for the one who loaded the machine.
- Night egg sacks in the water now rise to the surface for the guest too, instead of sinking out of sight.
- The other player now sits in the seat of the gyrocopter and other vehicles, instead of standing in the middle of it.
- The guest's inventory is now saved per world when the host saves to a new slot, and is no longer wiped while sitting in a vehicle.

## 0.2.28 — 2026-12-01

Boxes keep syncing after sea mines explode. Still a beta for 2 players; feedback is very welcome.

- Fixed: after a sea mine exploded, changes to boxes and containers stopped reaching the other player. The leftover of the exploded mine made the box sync stop on every check; it is now skipped.

## 0.2.27 — 2026-12-01

Version 0.2.27: The boat no longer goes into a rodeo when the net is lowered or raised. Still a beta for 2 players; feedback is very welcome.

- Fixed: the boat bucked back and forth for minutes after lowering or raising the net, even when playing alone.

  The mod's tilt limit kept levelling the boat while the net pulled the stern down; it now only applies for a few seconds after the mod itself has placed the boat, and the game's own buoyancy handles the rest.

## 0.2.26 — 2026-12-01

The other player now moves much more smoothly: their legs keep step with the ground, they change gait together with their body, and they no longer jump back now and then. Built lamps and dropped cables are also fixed. Still a beta for 2 players; feedback is very welcome.

- Smoother movement for the other player: the legs follow how they actually move on your screen, so the steps match the ground instead of sliding
- Running, crouching, swimming and climbing switch at the same moment as the body moves, not ahead of it; swings and the scanner play in step too
- The other player no longer jumps back when the connection hiccups; they slow down slightly instead
- Built lamps (and other built modules with an on/off button) now switch on and off for both players
- A cable end dropped on the ground no longer stays in the other player's hand
- Known: on/off buttons on machines are not synced yet

## 0.2.25 — 2026-11-30

Ladders are now shared between the players, plus fixes for the fabricator's small battery and for cables after loading another world. Still a beta for 2 players; feedback is very welcome.

- Extending a ladder extends it for the other player too
- The small battery made at the fabricator now shows up for the other player
- After Load world… in the Esc menu, cables the host had are no longer missing for the second player

## 0.2.24 — 2026-11-30

New save slots and autosaves, plus fixes for lost saves, growing lag for player 2 and a battery that never ran out. Still a beta for 2 players; feedback is very welcome.

- Esc > Save… now shows ten slots; a slot is only overwritten when you save into it yourself
- The mod's save every 10 minutes and the save when player 2 joins go to autosaves; the 5 newest are kept, whatever the world, under Load world… > Autosaves… and in the Host menu
- Every save is checked until the file is written and asked for again if it was not; the button shows Saving…, Saved or Save failed
- Loading a world right after start no longer says it does not exist when coopnet started late
- Player 2 no longer drifts more and more out of step at low frame rates (the mod now uses wall-clock time)
- A battery that player 2 charges from with a cable now drains for both players

## 0.2.23 — 2026-11-30

Fixes for anchors on a boat the other player is driving. Still a beta for 2 players; feedback is very welcome.

- Anchors no longer fall through the world when the player who is not driving drops or lifts them; they now stay under their spool
- The player who is not driving no longer lifts an anchor module many times a second while it winches up (new in 0.2.22)

## 0.2.22 — 2026-11-30

Fixes for items made by the other player turning into scrap, mooring lines, anchors and charging cables. Still a beta for 2 players; feedback is very welcome.

- Everything the other player made at a machine (parts, materials, backpack battery) is now picked up with E instead of turning into scrap; 0.2.20 only caught some of it. Rubbish and loot can still be scrapped as before
- Mooring lines reel in by themselves when let go, as in singleplayer, instead of standing straight up in their socket (also fixes lines already in saved worlds)
- An anchor dropped or lifted at the anchor module itself now follows for the other player too; a boat could stay stuck after mooring because of one only the host knew about
- A charging cable moved from one player to the other no longer disappears for the one watching
- A cable from a battery into the other player now shows the charging flow on both screens
- The updater and bug reports also use certifi's root certificates, for computers where GitHub gave CERTIFICATE_VERIFY_FAILED
- The log notes which hooks fire most, once a minute, to track down what costs performance

## 0.2.21 — 2026-11-30

Hotfix: the second player was thrown around the area when the other player carried a box on their back. Still a beta for 2 players; feedback is very welcome.

- A box stowed on the back (V) no longer gets fastened to the other player's own character, which threw them 100+ m and under the sea ("random teleporting")

## 0.2.20 — 2026-11-29

Fixes for crafting with two players, crafted items turning into scrap, the recycler display and the anchors while moored. Still a beta for 2 players; feedback is very welcome.

- Crafting no longer uses up the other player's backpack: when one player crafted, the materials came out of the friend's backpack, so the second player had nothing left to craft or build with
- Items made by the other player (backpack battery, parts, materials) are picked up with E instead of turning into scrap
- The recycler shows the same on both screens instead of jumping between two values
- Anchors no longer go up and down on their own while the boat is moored, and the second player's anchors only follow a settled state

## 0.2.19 — 2026-11-29

Fix for cables going through walls and the world for the other player, and more useful bug reports. Still a beta for 2 players; feedback is very welcome.

- Cables keep their shape for the other player instead of being rebuilt as a straight line through walls every minute or so
- A cable's flow direction (F) is no longer turned round for the other player when its shape arrives
- Bug reports keep the start of a long session, not only the last part, and include the game build and UE4SS version
- When the boat starts jolting, the log notes what is fastened to the hull and the cables around it, to track down the boat spasms
- Less noise in the logs, so a report reaches further back

## 0.2.18 — 2026-11-27

Hotfix: the players could not see each other, or saw each other with heavy lag, after the host went to the title screen and hosted again. Still a beta for 2 players; feedback is very welcome.

- After the host changes world (Esc, title screen, host again) both players see each other right away, without lag

## 0.2.17 — 2026-11-27

Fixes the boat stopping when the recycler runs while the other player drives, and the lag spike every couple of minutes. Still a beta for 2 players; feedback is very welcome.

- Recycler output on a moving boat no longer stops the boat or throws it around
- Lag spike every ~2 minutes: the mod now saves every 10 minutes, and both players save at the same moment
- Modules placed straight from the inventory (e.g. the big fuel reserve) are seen by both players
- A cable moved from one player to the other connects and charges correctly
- Charging between players is as fast as in singleplayer
- Fuel backpacks keep their fill level when handed to the other player
- Items put on a quay above the boat stay on the quay
- A held cable is dropped when you die
- Menu buttons work on the first click
- Enemies on land and big flying creatures go after the player who hits them; wrecks are seen by both
- Full disk: a clear message instead of a crash, and the session does not start
- Cables on land look the same for both players

## 0.2.16 — 2026-11-24

Less stutter for the host and a fix for the boat spinning after the other player builds on it. Still a beta for 2 players; feedback is very welcome.

- The host no longer gets a small hitch every second: the cable and power sync now spreads its work over several frames (bench: 62 hitches a minute down to 6).
- Modules the other player builds on the boat (lights, sockets, extenders) are now fixed into the hull like your own. Before, they could push the boat until it spun around or was thrown about, most of all while the second player was driving.

## 0.2.15 — 2026-11-24

Bug reports from inside the game, a smoother game for both players and a round of sync fixes. Still a beta for 2 players; feedback is very welcome.

- Report a multiplayer bug straight from the Esc menu, also after a crash.
- Less stutter: the mod does much less work per frame, especially in new areas, among swarms and while building.
- Fuel and power lines: the flow direction set with F is the same for both players.
- Boxes can be moved with F and hung on walls by both players.
- The boat's phone rings once for both; whoever answers takes the call.
- Weapons picked up with a short E stay weapons, ammo included.
- Power between the players charges smoothly.

## 0.2.14 — 2026-11-22

Hotfix for mooring and the other player's movement. Still a beta for 2 players; feedback is very welcome.

- Letting go of the mooring lines one player each no longer throws the boat about.
- Handing the boat over between players while moored is smooth: no more shaking.
- The boat takes no damage while a line is in and for 30 s after the last one is out.
- Boat health is now the same for both players.
- Lines put farther along the quay draw the boat along it, as in singleplayer; with two lines it locks once it lies still.
- The boat swings in flat against the quay instead of lying at an angle.
- Letting go of the last line: the boat drifts off slowly instead of jumping.
- A line stretched past its length (the boat's own, back at the old bollard) is let go instead of yanking the boat.
- Pulling in is smoother and lighter on the game.
- The other player's movement is smoother over Steam: late network packets no longer make them jump.

## 0.2.13 — 2026-11-21

Hotfix for 0.2.12: flying creatures were copied between the games and multiplied, and the second player lagged badly when arriving in a new area.

- Fixed: flying creatures (and other creatures near a player) were treated as dropped modules and multiplied between the games
- Fixed: the second player lagged heavily when many items arrived at once, for example when reaching a new area

## 0.2.12 — 2026-11-21

A big round of fixes for the boat, menus and the second player, tested together over a full evening. The boat now behaves for both players when mooring, releasing and changing driver, and the world menus work like singleplayer.

- Boat: releasing the mooring lines no longer makes the boat jump around, and the anchor button works right after releasing
- Boat: no more spinning and game freeze when the other player takes the wheel after the lines were released
- Boat: only one player can be at the wheel at a time
- Boat: no longer loses health at the quay when the other player takes over
- Boat: no more wobbling when the second player drives, and tilt forward/back is shown for both
- Boat: the driver is now seen standing at the wheel by the other player
- Boat: driving with a mooring line still in keeps the boat at the quay, like singleplayer
- Cables and mooring no longer come loose when the second player dies and respawns
- Swarm creatures no longer die from a single hit by the second player; kills by the second player count for both
- Egg sacks hit by the second player now hatch creatures for both
- Portable modules (like the petrol tank) dropped from the backpack now show up for the other player, and their fill level follows when carried and dropped
- Menus: Load world in the pause menu lists slots 1-10 and the other player follows; starting a new world no longer kicks the host out; empty slots on the Host page say "New world"
- Joining: a waiting screen with progress and a Cancel button instead of PRESS ANY KEY, and the second player gets in faster
- Less lag: menus no longer search the whole world every frame
- Fixed a crash in the helper when two copies started at the same time

## 0.2.10 — 2026-11-21

Bug fix: the boat no longer gets stuck after it has been moored.

- After mooring, the raised anchors stayed frozen in the water and held the boat, so it barely moved however hard the engines ran. Raised anchors now hang free under their spools again whenever the boat is not moored.
- When the second player drove the boat, the first player's game took every cable on the boat for a backpack cable and pulled them out and rebuilt them. Cables on the boat now stay as they are.

## 0.2.9 — 2026-11-20

Picking up, dropping and carrying for the second player: pickups are instant again, drops land on the deck, and crates can be carried on the back.

- Picking things up as the second player is instant again (it took about 3 seconds)
- Things the second player drops on the boat land on the deck instead of hanging in the air
- Crates put on the back (V) stay there, and the other player sees them on your back
- Fuel lines plugged into the backpack tank show for both players
- Scopes, badges and everything else fastened to a player show on the other player
- Portable modules built from a blueprint (petrol generator) now show for both, and are no longer queued twice
- Flamethrower: smoke and pilot flame are sent to the other player (the flame jet itself still to come)
- Photo drone: the other player should now see the drone while the body stays put (untested)

## 0.2.8 — 2026-11-19

Mooring, the recycler and saves: the boat is pulled in to the quay like in singleplayer, the recycler's output lands properly for both players, and multiplayer and singleplayer saves are now kept fully apart.

- Mooring: the lines pull the boat in to the quay and turn it straight; it slides along the quay and stops before the hull touches it
- A moored boat no longer takes damage, shakes for the other player or is thrown off when let go
- Anchors stay up while the boat is moored, for 30 s after, and when it gets throttle
- The boat keeps its speed when the other player takes the helm
- Recycler output no longer hangs in the air or bounces around for the other player
- Things that come to rest in mid-air are no longer stuck there
- A box built by one player now sits on the boat for the other player too
- Items with the same save id in both games no longer move or remove each other
- Multiplayer worlds are kept outside the game's save folder between sessions, so Continue in singleplayer never loads a multiplayer world
- The save terminal and save list can't touch singleplayer saves during multiplayer
- Looking at the other player's head to share power works again

## 0.2.6 — 2026-11-18

The mod can now update itself: when a new version is out, an update button shows up in the main menu. Run this installer once by hand; after that, updates come from inside the game.

- New: "Update multiplayer to x.y.z" button under Multiplayer in the main menu when a newer release is on GitHub
- The update is downloaded and checked against GitHub's checksum, then the game closes, the installer runs silently (Windows asks for permission once) and the game starts again through Steam
- Only the installer and the manual zip check for updates; the Nexus download does not

## 0.2.5 — 2026-11-18

First full release: the boat now holds still for both players, and the other player looks and acts much more like a real player. Feedback is very welcome.

- Things on the boat no longer shake or bounce, and the whole boat no longer trembles for the player who isn't driving
- The recycler on the boat no longer throws the boat around or tears loose
- Anchors follow the boat for both players; the boat no longer lurches when the other player takes the helm
- Moving a mooring line along the quay pulls the boat there
- Mooring lines work for both players: no stiff lines, no shaking, no boat racing off
- The boat no longer shook or flew off at full throttle
- The steering wheel no longer turns sideways for the other player
- Boat paint shows the same for both players
- The other player's backpack, paint colour, weapons and tools show in the right colours
- The electric pistol in the other player's hand: aiming pose, power cable and lightning
- The other player no longer floats above the ground
- Flying the photo drone no longer turns the other player into the drone
- A dot with the other player's name, up to 300 m
- The shark no longer hunts players who leave it alone
- No more endless night swarm creatures from the sea
- New: join a host by IP address or name (also over Tailscale/VPN)

## 0.2.0 — 2026-11-18

Beta update: the other player now moves like a real player, and a moored boat lies still at the quay. Still a beta for 2 players; feedback is very welcome.

- The other player is animated: walking and running in every direction, sprinting, crouching, jumping and falling, swimming, diving, climbing ladders and building with their hands
- The power socket on the other player's chest stays on the body instead of trailing behind
- A moored boat no longer rides the waves; it lies still at the quay for both players, also while the grinder runs
- The boat can no longer tip over and sink when the other player takes it over or casts off
- The boat no longer drifts away for the guest while it is moored
- coopnet is no longer a single packed exe, which some virus scanners flagged by mistake
- New manual install: a zip you extract into the game folder, for those who would rather not run an installer
- Menu buttons react more reliably, also when the game runs in a split screen

## 0.1.1 — 2026-11-17

Beta fix: the installer now finds The Last Caretaker in any Steam library folder. Still a beta for 2 players; feedback is very welcome.

- The installer looks through all your Steam library folders and picks the one that has the game, instead of trusting an old registry entry that could point to the wrong drive
- If it still guesses wrong you can pick the folder yourself; it checks that the game is there

## 0.1.0 — 2026-11-17

First public beta of CaretakerZ, an unofficial co-op mod for The Last Caretaker. This build is for beta testing with 2 players only. Expect bugs. Everyone is more than welcome to try it and send feedback: crashes, desyncs, anything that feels off.

- Multiplayer menu in the main menu: host a new world online (Steam) or on LAN, load your multiplayer worlds, invite to clipboard
- Player name at the top of the multiplayer menu, shown to the other player
- Friend list: add a friend by Steam id or invite code, both accept, then you see each other's status (in the menu, hosting) even when set to invisible in Steam, and can join from the list
- LAN: servers on your network show up in the multiplayer menu
- If the host quits or loses connection, the guest gets a dialog: wait for the host (rejoins when it is back) or quit
- Multiplayer worlds are saved separately from your singleplayer saves; singleplayer saves and autosaves are protected during a session
- Synced: players, the boat, doors, power and cables, building, items, inventories, weather, ocean loot, sharks and swarm creatures, machines, repairs
- Known issues: the moored boat can move more than in singleplayer; join from the main menu, not from inside a running world; item charge and wear are not synced; only 2 players
- Back up your saves before testing (%LOCALAPPDATA%\Voyage\Saved\SaveGames)
