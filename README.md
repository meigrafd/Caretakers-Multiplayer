# Caretakers Multiplayer: co-op mod for The Last Caretaker (beta)

Made out of love for The Last Caretaker. Built for my two kids; perhaps someone else would like to give it a try.

Windows and Linux (Steam + Proton, experimental)

Beta: tested with 2 players, also over Steam between two computers. Expect bugs. Testers and feedback are very welcome.

Unofficial fan mod, not affiliated with the developers of The Last Caretaker.

## Download and install

Get the latest version under [Releases](https://github.com/meigrafd/Caretakers-Multiplayer/releases/latest).

- **Installer:** run `Caretakers-Multiplayer-Setup-x.y.z.exe`. It finds the game through Steam's library list. Windows may say *Windows protected your PC* because the mod is not code signed. Click **More info**, then **Run anyway**.
- **Manual:** install [UE4SS v4.0.0](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0) into `Voyage\Binaries\Win64`, then extract `Caretakers-Multiplayer-x.y.z-manual.zip` into the game folder (the one with `Voyage.exe`).
- **Linux** (Steam + Proton, experimental): run `Caretakers-Multiplayer-Setup-x.y.z.AppImage` (make it executable first). It installs, updates and starts the mod. Made by [WeslieDE](https://github.com/WeslieDE); see [installer-linux](installer-linux/README.md).

Start the game and click **Multiplayer**. Both players need the same version.

### Uninstall

- **Installer:** close the game, run the setup again and pick **Uninstall the mod** (or remove *Caretakers Multiplayer* in Windows' list of installed apps). It asks whether the mod's own data and the mod loader UE4SS should go too.
- **Manual and Linux:** delete `ue4ss\Mods\CoopSync` in `Voyage\Binaries\Win64`. Without other UE4SS mods, also delete `dwmapi.dll` and the `ue4ss` folder there.

Your multiplayer worlds stay in `%LOCALAPPDATA%\Voyage\Saved\CoopWorlds`; singleplayer saves are not touched.

## Is it safe? What is in the download

It's fair to be careful with a mod that ships an exe and a DLL. Here is everything in it, and how to check it yourself.

| File | What it is |
|---|---|
| `dwmapi.dll`, `ue4ss\UE4SS.dll` and the rest of `ue4ss\` | [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) v4.0.0, the standard open source mod loader for Unreal Engine games (MIT). `dwmapi.dll` is how UE4SS loads itself into the game. The files are the official release, unmodified: the build downloads them and checks the SHA-256 (`package.py`). They are not stored in this repo. |
| `ue4ss\Mods\CoopSync\Scripts\*.lua` | The mod itself, plain Lua you can read: [`mod/CoopSync/Scripts`](mod/CoopSync/Scripts). It runs inside the game through UE4SS and syncs players, the boat, doors, items, power, building and so on. |
| `ue4ss\Mods\CoopSync\coopnet\coopnet.exe` (and the files next to it) | The network helper: [`coopnet/`](coopnet), Python compiled to an exe with [Nuitka](https://nuitka.net) so you don't need Python installed. The Lua mod starts it and talks to it through two text files. Details below. |
| `Caretakers-Multiplayer-Setup-x.y.z.exe` | The installer, made with [Inno Setup](https://jrsoftware.org/isinfo.php) from [`installer/caretakerz.iss`](installer/caretakerz.iss). |

**What coopnet does, and nothing else:**

- Sends game messages to the other player through Steam's own networking (`SteamNetworkingMessages` in the game's `steam_api64.dll`), or with LAN play over UDP ports 47020 (game) and 47021 (finding servers on the local network).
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

The mod only talks to the other player you choose to play with (through Steam, or directly on your LAN or by IP), and to GitHub to check for a newer release of this mod. It sends no data to the developer or anyone else. To turn off the update check, delete `update.ini` in `Voyage\Binaries\Win64\ue4ss\Mods\CoopSync`.

## Code signing

The installer is not code signed. A code signing certificate would show the developer's legal name, and free signing for open source projects requires a larger project than this one for now. Instead, every file can be checked against this repo (see *How to check a download* above), or you can build it yourself from the source below.

- Releases are built only by the [release workflow](.github/workflows/release.yml) from the source in this repo.
- Committer, reviewer and approver: [Bemno](https://github.com/Bemno), the only maintainer. Changes from others (pull requests) are reviewed before they are merged, and every release is approved by hand.
- The repository account uses two-factor authentication.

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

## Finding the others

Every other player's name stands above their head, turned toward you (seen like the player, not through walls). They also carry a dot with their name, meant to be seen through walls up to 300 m; in recent tests it did not show. Press **F6** to show every player's dot with name and distance however far away they are; press **F6** again for the near dots only.

## Host settings

In a session, open the pause menu and click **Host settings…**. The host clicks a row to change it; guests see the same page read only. The host's values are kept in `ue4ss\Mods\CoopSync\io\main\state.json` (under `hostSettings`) and sent to each guest when it joins.

- **Debug messages:** off by default. On, the mod also writes its debugging lines, marked `[DEBUG]` (hooks set up, objects found, timings, memory, positions, weather, menu and sync traces), to the UE4SS console and to `ue4ss\Mods\CoopSync\coopsync_main.log`, and does the extra work only they need. Useful when hunting a bug; with many players leave it off. Important messages (errors, warnings, players joining and leaving, worlds, saves, settings) are always written, whatever this says. Outside a session the same switch is in the **Multiplayer** menu (your own value); in a session the host's value counts for everyone.

UE4SS ships with its console switched off. To see it, set `ConsoleEnabled = 1` (a text window) or `GuiConsoleEnabled = 1` and `GuiConsoleVisible = 1` (UE4SS's own window) in `ue4ss\UE4SS-settings.ini`. The text window cannot show letters like å, ä, ö, so the mod writes them there as a, a, o; the log files keep them.
- **Desync hints:** show a row in the pause menu when the worlds drift apart.
- **Kick at ping over:** off, 500, 1000 or 2000 ms, held for 20 s.
- **Kick after no response for:** off, 30, 60 or 120 s without an answer.
- **Max players (next joins):** 2 to 8; who is in stays.
- **Skills and enhancements:** shared (default) or separate. Shared: a skill or enhancement anyone unlocks is unlocked for everyone, and it takes everyone's points. Separate: level and experience stay shared, so everyone has the same points, but each player spends them on their own skills and enhancements; the build and craft recipes a skill unlocks go only to the player who holds it. A guest's own skills are kept on the guest's computer per host and world (`io\main\state.json`, under `guestProgression`); the first time in separate mode a guest starts with none and all its points free. Switching back to shared merges everyone's skills again.
- **Silent autosave:** every 10 min (default), every 2, 5 or 30 min, or off. The host saves the world into an autosave (`Auto-….sav`, the five newest are kept) without the game's save notice; the host's own Save in the menu and the save made for a joining player are not affected. Off means no periodic saves at all: only those two save the world then.
- **Autosave note:** on (default) or off. A small "Saved" in the top right corner for a moment when a silent autosave has been written, so you can see that it works.
- **Modules paused after errors / Retry paused modules:** parts of the mod that kept failing, and a button to run them again.

To kick a player by hand, open **Players** in the pause menu and click the player's row twice within 5 s.

## Where are my multiplayer worlds?

Multiplayer worlds are kept apart from your singleplayer saves, so neither the game's load menu nor Steam Cloud mixes them up:

- **Between sessions** they are in `%LOCALAPPDATA%\Voyage\Saved\CoopWorlds` (the slots as `Slot1.sav` … `Slot10.sav`, imported and other worlds under their names, autosaves as `Auto-….sav`, the game's backups in `.backups`, deleted worlds in `.deleted`; until 0.3.30 these two were named `.kopior` and `.borttagna`, and are renamed at the first start).
- **During a session** coopnet moves them into `SaveGames\Coop` for the game to load and save, and back out when the session ends. So `SaveGames\Coop` disappearing when you quit is normal; nothing is lost.
- **To play a singleplayer world with others:** Multiplayer → Host → click an empty slot → **Use a singleplayer save…** and pick it. It is copied; your singleplayer save stays as it is.

## Known issues

- Up to 8 players (a host and seven guests), but so far only played with 2: with more, expect bugs.
- Join from the main menu, not from inside a running world.
- Item charge and wear are not synced.

## Feedback

Bug reports, ideas and finding someone to play with: [Discord](https://discord.gg/X2AnHgQB2X), or open an issue here. Contact: bemno@tutamail.com

## Contributors

- [WeslieDE](https://github.com/WeslieDE): the Linux launcher (AppImage)
- [Vxlancity](https://github.com/Vxlancity): performance and robustness pass over the mod and coopnet (0.2.43); mod sync from host to guest, full cable refunds and steady cables on a jumping boat (0.2.45); fabricator materials kept on the mirror side and silent log errors fixed (0.2.46)

Thanks! Pull requests are welcome.

## License

Copyright (c) 2026 Bemno. Licensed under the GNU General Public License v3.0, see [LICENSE](LICENSE): you may use, change and share the code, but anything you distribute that is based on it must be released under the same license, with its source. Versions up to 0.2.6 were released under the MIT license.

The release files include UE4SS (MIT license, copyright the UE4SS team).
