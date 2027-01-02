# Caretakers Multiplayer

**An unofficial multiplayer co-op mod for [The Last Caretaker](https://store.steampowered.com/app/1783560/The_Last_Caretaker/).**

Turn your solitary journey into a shared adventure. Explore the drowned world together, build and maintain your floating home, operate machinery, fight hostile creatures and work towards restoring humanity — together.

Caretakers Multiplayer is an independent continuation and extensive development of the original multiplayer project by [Bemno](https://github.com/Bemno/Caretakers-Multiplayer).

Unofficial fan-made modification. Not affiliated with or endorsed by the developers of The Last Caretaker.

---

## Highlights

- **Up to 8 players** – Host a session with up to seven additional players.
- **Steam, LAN and direct IP** – Play through Steam networking or connect directly over your local network or IP address.
- **Shared world** – Players, structures, vehicles, machinery, power systems and environmental interactions are synchronized.
- **Independent exploration** – Players can explore different areas of the world while their actions are preserved in the host's world.
- **Finding each other** – Every player has a colour of their own; names above the heads and small markers show where the others are, through walls if you like.
- **Advanced world synchronization** – Automatic detection and repair of differences between players' worlds.
- **Shared progression** – Choose between shared or separate skill and enhancement progression.
- **Persistent multiplayer saves** – Dedicated save slots, automatic backups and configurable silent autosaves.
- **Vehicles and boats** – Synchronization of movement, controls, vehicle states, boat handling and mooring.
- **Creatures and combat** – Hostile creatures, attacks, damage, deaths and environmental encounters are shared.
- **Integrated management** – Host settings, player management, diagnostics and in-game updates.
- **Cross-platform support** – Windows and experimental Linux support through Steam Proton.

## Features in Detail

### Multiplayer and Networking

Caretakers Multiplayer uses a host-based architecture. One player hosts the world while other players connect as guests.

- Host and join sessions directly from the Multiplayer menu; a double click on a host joins it.
- Steam networking with friend invites.
- LAN discovery and direct IP connections.
- Support for up to 8 players.
- Player names, positions, animations, equipment and interactions are synchronized.
- Players can explore independently instead of having to stay together.
- Players joining later receive the current world state.
- Automatic compatibility checks prevent connections between incompatible builds.
- Network diagnostics and configurable connection timeouts.

### Finding Each Other

- Every player gets a colour of their own from the host, and keeps it after a rejoin. On the Settings page of the Multiplayer window each player can choose a colour that is free; the Players page shows each player's colour as a small square.
- Up to 100 m another player's name stands above their head in that colour, through walls too.
- Farther away a small marker in their colour shows where they are, through walls too: an arrow pointing down or a dot, with a preview on the Settings page.
- A player you are not looking at, even one behind you, gets a small arrow at the edge of the screen pointing their way.
- How far the markers reach (off, 300, 500, 1000 or 2000 m), whether names and markers show through walls, the arrow at the screen edge, and the markers' shape are each player's own settings. The Players page hides the marker of a single player.

### World and Environment Synchronization

The goal is to make the multiplayer world behave as consistently as possible across all connected players.

Synchronized elements include:

- Doors, elevators and large container doors.
- Switches, terminals and interactive objects.
- Building, dismantling and movable objects.
- Blueprints and construction progress.
- Cables, electrical connections and socket states.
- Machinery, fabricators and recyclers.
- Machine ownership and operating states.
- Environmental interactions, weather and time of day.
- Ocean loot and other world objects.

World changes are retained even when players are in different areas. Changes made in areas that are not currently loaded by the host are preserved and applied when those areas become available again.

An automatic synchronization and repair system detects differences between players' worlds and attempts to restore the host's authoritative state.

### Boats and Vehicles

Vehicles and boats are an important part of The Last Caretaker. Their synchronization goes beyond simply sharing player positions.

**Boats:**
- Movement, position and rotation.
- Steering, throttle and anchor states.
- Mooring and docking.
- Cables and connections attached to boats.
- Cargo and objects placed on decks.
- Boat protection while anchored or moored.

**Vehicles:**
- Jet skis, forklifts and gyrocopters.
- Vehicle movement and positioning.
- Driver synchronization and animations.
- Steering, controls and vehicle-specific animations.
- Engine sounds, lights and other vehicle effects.
- Vehicle condition and damage states.
- Forklift operation and transported cargo.

### Text Chat

- Press **Enter** to write to everyone in the session, **Enter** again to send, **Esc** to close without sending.
- Messages stay on the screen for 12 seconds, then fade; opening the line shows the last eight again.
- The game takes no input while you type, so your character stands still.
- While a window is open (the inventory, the map, a terminal) you still see new messages, but cannot write until you close it. Nothing shows over the Esc menu: messages wait until you close it.
- The Settings page of the Multiplayer window has the text size (80 to 150%), how dark the panel behind the chat is, how long messages stay, and plain white names. These are for your own game only.
- The mouse pointer shows while the line is open. Two tabs above it, **Crew** (this session) and **World**, are changed with a click or the **Tab** key.

#### World chat

A text chat with everyone who plays The Last Caretaker with this mod and has joined it, whatever game they are in. It is off until you join.

- Join with the button on the **World** tab, or with *World chat* on the Settings page of the Multiplayer window (also on the title screen). It stays on until you switch it off there.
- It works while you play alone too: **Enter** then opens the line on **World**.
- It is public: everyone in it can read what you write, and they see your Steam name and can find your Steam profile. No person moderates it; each game filters what it shows by itself.
- The filter hides messages with a link (also a disguised one, or one split over several messages), repeats, the same text from several players, and more than five messages from one player in ten seconds (more than one if the player's Steam account is at level 0). A whole sentence in capitals is shown in small letters, and a name that is a link or an advert is shown as `Player 1234`.
- What looks like a scam is folded up as *Possible scam, click to show*; the click works while the line is open. *Scam filter* on the Settings page makes this stricter or switches it off.
- Who goes on with it is muted in your game for ten minutes, the second time until you close the game. A grey line says so, and a click on it while the line is open undoes the mute.
- Your own message is checked for links, repeats and too many at once before it is sent. If it is stopped, it stays in the line and a note says why. Others can still miss one that was sent, for example when several players write the same text.
- The filter goes by rules and word lists: some spam gets through, and some harmless messages are hidden or folded. Put a blank after a full stop: `the lighthouse.top floor` looks like a link. When very many players write at once, some messages are left out. It does not look for insults, and it cannot remove anyone from the chat: a mute counts only in your own game. Insults are covered only by Steam's own chat filter, as set in your Steam account. You cannot report a player here yet.
- The crew chat is never filtered.
- World messages are marked `[World]`. Click a name while the line is open to mute that player, click the note that appears to undo it. The Settings page can unmute everyone, also those muted for spam.
- It runs over a Steam lobby, so it needs Steam. When a room is full another one is opened, so with very many players not everyone is in the same room.

### Creatures and Combat

Hostile creatures and combat interactions are synchronized across the session.

- Creatures and their positions.
- Creature movement and AI interactions.
- Attacks, visual effects and damage.
- Player interactions with hostile creatures.
- Creature deaths and destroyed egg sacks.
- Shared consequences of combat, including persistent world changes.

Creature encounters are coordinated through the host, ensuring that defeated enemies do not simply reappear for other players.

### Inventory and Progression

Multiplayer sessions maintain separate player inventories while sharing the underlying world.

- Player equipment and inventory persistence.
- Weapons, tools and carried items.
- Backpack and equipment states.
- Inventory restoration when reconnecting.
- Shared player level and experience.
- Configurable skill and enhancement progression.

The host can choose between two progression modes:

**Shared progression (default)**

Skills and enhancements unlocked by any player are unlocked for everyone. Unlocking them consumes the shared skill points.

**Separate progression**

All players share the same level, experience and available skill points, but spend their points independently. Skills, enhancements and their associated crafting or building unlocks belong to the player who unlocked them. A guest's own skills are kept on the guest's computer per host and world; switching back to shared merges everyone's skills again.

### Saves and World Management

Multiplayer worlds are kept separate from normal single-player saves.

- Up to ten dedicated multiplayer save slots.
- Import existing single-player worlds without modifying the original saves.
- Automatic world transfer when joining a session.
- Configurable silent autosaves.
- A configurable number of autosaves kept.
- Automatic backups and recovery support.
- Persistent world changes across sessions.

The host controls the multiplayer world and its save data.

#### Where are my multiplayer worlds?

Multiplayer worlds are kept apart from your singleplayer saves, so neither the game's load menu nor Steam Cloud mixes them up:

- **Between sessions** they are in `%LOCALAPPDATA%\Voyage\Saved\CoopWorlds` (the slots as `Slot1.sav` … `Slot10.sav`, imported and other worlds under their names, autosaves as `Auto-….sav`, the game's backups in `.backups`, deleted worlds in `.deleted`; until 0.3.30 these two were named `.kopior` and `.borttagna`, and are renamed at the first start).
- **During a session** coopnet moves them into `SaveGames\Coop` for the game to load and save, and back out when the session ends. So `SaveGames\Coop` disappearing when you quit is normal; nothing is lost.
- **To play a singleplayer world with others:** Multiplayer → Host → click an empty slot → **Use a singleplayer save…** and pick it. It is copied; your singleplayer save stays as it is.

### Host Settings and Administration

The host changes the settings on the Settings page of the Multiplayer window (in a session also through **Host settings…** in the pause menu). They are kept in `ue4ss\Mods\CoopSync\io\main\state.json` and sent to each guest.

Available settings include:

- Maximum player count (2–8).
- Shared or separate skills and enhancements.
- The distance at which a player far from the others gets a zone of their own, where creatures, loot and machines run as if the host were there.
- How far a backup station may be to be offered as a respawn point.
- Configurable autosave intervals, optional autosave notifications and how many autosaves are kept.
- Desync hints.
- Automatic kicking based on excessive ping or missing responses.
- Player collision: whether players block each other or walk through each other.
- Boat protection while anchored or moored.
- Debug logging and diagnostic options.

Guests can view the host's settings but cannot change them; the player markers are each player's own setting.

The host can also manage connected players and remove individual players from a session (Players page, **Kick**).

---

## Download and Installation

Get the latest version from the [GitHub Releases](https://github.com/meigrafd/Caretakers-Multiplayer/releases/latest) page.

- **Installer:** run `Caretakers-Multiplayer-Setup-x.y.z.exe`. It finds the game through Steam's library list. Windows may say *Windows protected your PC* because the mod is not code signed. Click **More info**, then **Run anyway**.
- **Manual:** install [UE4SS v4.0.0](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0) into `Voyage\Binaries\Win64`, then extract `Caretakers-Multiplayer-x.y.z-manual.zip` into the game folder (the one with `Voyage.exe`).
- **Linux** (Steam + Proton, experimental): run `Caretakers-Multiplayer-Setup-x.y.z.AppImage` (make it executable first). It installs, updates and starts the mod. Made by [WeslieDE](https://github.com/WeslieDE); see [installer-linux](installer-linux/README.md).

Start the game and click **Multiplayer**.

All players must use the same mod version.

### Uninstall

- **Installer:** close the game, run the setup again and pick **Uninstall the mod** (or remove *Caretakers Multiplayer* in Windows' list of installed apps). It asks whether the mod's own data and the mod loader UE4SS should go too.
- **Manual and Linux:** delete `ue4ss\Mods\CoopSync` in `Voyage\Binaries\Win64`. Without other UE4SS mods, also delete `dwmapi.dll` and the `ue4ss` folder there.

Your multiplayer worlds stay in `%LOCALAPPDATA%\Voyage\Saved\CoopWorlds`; singleplayer saves are not touched.

## Known Limitations

- Although the mod supports up to eight players, testing with larger groups is still limited.
- To join, go back to the main menu first: joining from inside your own running world is refused. A session can be joined at any time, however long it has been running.
- Some recently implemented synchronization features still require additional in-game testing.
- Bugs and occasional desynchronization can occur.

## Is it safe? What is in the download

It's fair to be careful with a mod that ships an exe and a DLL. Here is everything in it, and how to check it yourself.

| File | What it is |
|---|---|
| `dwmapi.dll`, `ue4ss\UE4SS.dll` and the rest of `ue4ss\` | [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) v4.0.0, the standard open source mod loader for Unreal Engine games (MIT). `dwmapi.dll` is how UE4SS loads itself into the game. The files are the official release, unmodified: the build downloads them and checks the SHA-256 (`package.py`). They are not stored in this repo. |
| `ue4ss\Mods\CoopSync\Scripts\*.lua` | The mod itself, plain Lua you can read: [`mod/CoopSync/Scripts`](mod/CoopSync/Scripts). It runs inside the game through UE4SS and syncs players, the boat, doors, items, power, building and so on. |
| `ue4ss\Mods\CoopSync\coopnet\coopnet.exe` (and the files next to it) | The network helper: [`coopnet/`](coopnet), Python compiled to an exe with [Nuitka](https://nuitka.net) so you don't need Python installed. The Lua mod starts it and talks to it through two text files. Details below. |
| `Caretakers-Multiplayer-Setup-x.y.z.exe` | The installer, made with [Inno Setup](https://jrsoftware.org/isinfo.php) from [`installer/caretakerz.iss`](installer/caretakerz.iss). |

**What coopnet does, and nothing else:**

- Sends game messages to the other players through Steam's own networking (`SteamNetworkingMessages` in the game's `steam_api64.dll`), or with LAN play over UDP ports 47020 (game) and 47021 (finding servers on the local network).
- Only if you join the world chat: finds or opens a hidden Steam lobby for this mod, and sends and receives the world chat's messages through it. Leaving the world chat or closing the game leaves the lobby.
- Sends the host's save file to the guest when you join, and keeps a copy of your singleplayer saves while a multiplayer session runs, so multiplayer never changes them (`saves.py`).
- Reads and writes the clipboard for *Copy invite* (`clip.py`).
- Checks this repo's latest release on GitHub for the in-game update button (`update.py`). The installer it downloads is checked against the SHA-256 GitHub reports before it runs.

It does not collect or send anything else, and it has no other servers.

**How to check a download:**

- Every release is built by [GitHub Actions](.github/workflows/release.yml) from the source in this repo at the release tag. The build log is public, and the release notes link to it.
- Each release lists SHA-256 checksums (also in `SHA256SUMS.txt`).
- Each file has a signed build attestation from GitHub. With the [GitHub CLI](https://cli.github.com):
  ```
  gh attestation verify Caretakers-Multiplayer-Setup-x.y.z.exe --repo meigrafd/Caretakers-Multiplayer
  ```
  This proves the file was built by this repo's workflow and not changed afterwards.

## Privacy

The mod only talks to the players you choose to play with (through Steam, or directly on your LAN or by IP), and to GitHub to check for a newer release of this mod. There are two exceptions, and both are up to you: the world chat, which is off until you join it (see below), and a bug report, which goes to the developers only when you send one (the logs, without names, IP addresses, Windows account and computer names). It sends no other data to anyone. To turn off the update check, delete `update.ini` in `Voyage\Binaries\Win64\ue4ss\Mods\CoopSync`.

While you are in the world chat, your game is in a Steam lobby with players you do not know. What you write there goes through Steam to everyone in it, and they see your Steam name and Steam ID, and with that your profile. The mod does not write world chat messages, or the names and Steam IDs of the people in it, to its logs. Where the mod and coopnet cannot use shared memory (the mod's DLL is missing or could not open it), they pass everything to each other through the files `in.log` and `out.log` in the mod's `io` folder on your computer, and world chat messages, names and Steam IDs are in those files too. The names and Steam IDs of players you mute are kept in the mod's `state.json` on your computer. The spam filter runs on your computer and sends nothing anywhere; whom it has muted it forgets when the game closes.

## Code signing

The installer is not code signed. A code signing certificate would show the developer's legal name, and free signing for open source projects requires a larger project than this one for now. Instead, every file can be checked against this repo (see *How to check a download* above), or you can build it yourself from the source below.

- Releases are built only by the [release workflow](.github/workflows/release.yml) from the source in this repo.
- Every release is started and approved by hand.

## Feedback

Bug reports and ideas: open an [issue](https://github.com/meigrafd/Caretakers-Multiplayer/issues). Pull requests are welcome.

## Build it yourself

Windows, Python 3.13 and [Inno Setup 6](https://jrsoftware.org/isinfo.php):

```
py -3.13 -m pip install nuitka==4.3.5 pytest==9.2.0
py -3.13 -m pytest -q coopnet
py -3.13 package.py 0.0.0
```

The Lua side has tests of its own for the parts that need no game (the link to coopnet, joining with several guests). They run the mod's scripts in a real Lua 5.4:

```
py -3.13 -m pip install lupa
py -3.13 -m pytest -q luatests
```

The files end up in `dist\`.

### Test with bots

`bench\bots.py` starts headless guests that join a session you host on the LAN, so the host's side (joining, slots, sending the world, passing lines on between players, traffic, kicking) can be tried with up to seven guests on one PC. Each bot is a coopnet from the source folder plus a stand-in for the mod: it says hello, takes the world, reports ready, sends its name and walks in a circle around the host, and answers pings. It does not load a game, so it does nothing else in the world.

Host first (Multiplayer → Host on LAN), then:

```
py -3.13 bench\bots.py 3
```

The number is how many bots (1 to 7). They join the host on this PC; `--host <ip>` joins one on another PC. They report the game's mod list, found through Steam (`--mods <mods.txt>` names another), `--seconds` makes them leave after a while, Ctrl+C makes them leave at once. Everything they write goes to a temp folder (`--keep` keeps it for the logs); your saves and logs are not touched.

### Test with real copies of the game

`bench\rig.py` runs a host and guests as real copies of the game on one PC, in a copy of one of your worlds, and lets you, a script or an AI tell each of them what to do: walk, use, build, plug cables, chat. `compare` lists what differs between the two games.

```
py -3.13 bench\rig.py start Slot3
py -3.13 bench\rig.py guest state
py -3.13 bench\rig.py compare radius=20
py -3.13 bench\rig.py stop
```

Your PC has to run the game twice at the same time. Close your own game first. All commands and the limits are in [bench/README.md](bench/README.md).

## License

This project is licensed under the **GNU General Public License v3.0 (GPL-3.0)**.

You may use, modify and distribute the source code under the terms of this license. Distributed derivative works must also comply with GPL-3.0, with their source.

This project builds upon the original work by [Bemno – Caretakers Multiplayer](https://github.com/Bemno/Caretakers-Multiplayer), copyright (c) 2026 Bemno. All original contributions remain credited to their respective authors. Versions up to 0.2.6 were released under the MIT license.

The distributed packages also include UE4SS, which is licensed separately under MIT (copyright the UE4SS team).

See [LICENSE](LICENSE) for the full license text.

## Credits and Acknowledgements

Special thanks to:

- **[Bemno](https://github.com/Bemno/Caretakers-Multiplayer)** – Original multiplayer project and foundation this project builds upon.
- **[Vxlancity](https://github.com/Vxlancity)** – Earlier performance and synchronization improvements (0.2.43 to 0.2.46).
- **[WeslieDE](https://github.com/WeslieDE)** – [Linux AppImage installer](installer-linux/README.md).
- **[AgentKush](https://github.com/AgentKush)** – Text chat and world chat, and fixes for saves, lost items and crashes (0.3.37).

Thanks to everyone contributing feedback, testing and bug reports.

---

**Project:** [Caretakers Multiplayer](https://github.com/meigrafd/Caretakers-Multiplayer)  
**Original project:** [Bemno/Caretakers-Multiplayer](https://github.com/Bemno/Caretakers-Multiplayer)  
**Changelog:** [CHANGELOG.md](CHANGELOG.md)