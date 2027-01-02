# Test rig and bots

`rig.py` runs a host and one or more guests as real copies of the game on one PC, in a copy of one of your worlds, and lets you, a script or an AI tell each of them what to do: walk, use, build, plug cables, chat. It answers the question most changes to this mod end with: does the other player see the same? No second person needed.

| File | What it is |
|---|---|
| `rig.py` | the test rig: start, stop, all commands |
| `rig.lua` | its other half, run inside the game |
| `RIG-AI.md` | instructions to hand to an AI |
| `bots.py` | stand-in players without a game, to fill a session |
| `probe_*.lua` | single measurements in a running game |

## What you need

- **Windows**, Python 3.13, and The Last Caretaker from Steam, with Steam running. One copy of the game is enough, it is started twice.
- **The mod installed in the build you want to test.** The rig plays what is installed, not the source folder. Build and install first.
- **A PC that runs the game twice at the same time.** One guest means two full games, each in a 1280 x 720 window.

| | |
|---|---|
| Memory | about 4.5 GB for each copy of the game, on top of what Windows uses |
| Processor and graphics card | enough for two games at once; if yours just manages one, this is not for it |
| Tested on | Ryzen 9 9950X3D, Radeon RX 9070 XT, 48 GB: one host with two guests. Nothing smaller was tried yet |

- **Your own game closed.** All copies share your saves, so the rig refuses to start while the game runs, and you should not play while it does.
- An AI only if you want one. Everything works by hand too.

`bots.py` needs next to nothing and runs seven players at once, but it only finds faults on the host's side (joining, slots, traffic): a bot has no game that could show something wrong. Bots can join a host the rig has started (`bots.py 3 --build <text in the installed Scripts\buildid.lua>`).

## A first run

```
py -3.13 bench\rig.py start Slot3
py -3.13 bench\rig.py host state
py -3.13 bench\rig.py guest goto at=player1
py -3.13 bench\rig.py guest usable
py -3.13 bench\rig.py guest use at=<key from the line before>
py -3.13 bench\rig.py compare radius=20
py -3.13 bench\rig.py stop
```

`start <world> [guests=1]` copies the world to `RigTest` and plays only in that copy. `start` without a world takes a fresh copy of the same world again, so that no test begins with what the one before left lying about. `save` and then `start keep=true` loads the copy as saved: many faults show only after that. `stop` closes the copies, removes the copied world and the `steam_appid.txt` that lets a second copy start. It also points Continue on the title screen back to your own last game. What a session leaves as the guest's copy (`_client.sav`) is from the rig afterwards.

Your worlds and singleplayer saves are copied to `bench\.rig\saves-<time>` first, the last three are kept. `stop` names worlds that were there before and are not now; it puts nothing back by itself.

## How it answers

Every command prints JSON. Exit code 0: done. 1: refused or failed (`{"error": "..."}`), or `compare` found a difference. A copy that crashed is named within a second or two, with the error and the folder of the game's crash report; `save` at the host, then `start` without a world brings all of them back.

`<who>` is `host`, `guest` (or `guest1`), `guest2` and so on. Any other name is taken as the io folder of a game you started yourself: `main` is the normal one. Commands that change something change your real world there.

Places are `x,y,z` in the game's centimetres. Wherever a place fits, a **key** or `player2` fits too. A key names an object and is the same in all games of a session; `near`, `usable` and `sockets` list them. After a reload (`save`, `start`) things built in the session before have other keys.

## Commands

`py -3.13 bench\rig.py <who> <command> [name=value ...]`

| Command | Takes | Does |
|---|---|---|
| `state` | | place, view, health, inventory, what is under the crosshair, the other players |
| `near` | `radius` (10 m) `class` `at` `limit` (40, 0 = all) | saved objects around, nearest first, without what players wear |
| `usable` | `radius` (5 m) `limit` | parts the use key works on |
| `sockets` | `radius` (10 m) `free=true` `fits=<socket>` `limit` | cable sockets; `fits`: those that go with that one |
| `cables` | `radius` (30 m) `limit` | cables and where their ends sit |
| `goto` | `at` `side` (0, 90, 180, 270) `yaw` | teleports once the ground there is loaded; for a key: before its middle, turned to it; without `side` before its broad side |
| `walk` | `at` `within` (0.6 m) | on foot in a straight line; `arrived: false` when stuck |
| `look` | `at`, or `yaw` `pitch` | turns, says what is under the crosshair then |
| `use` | `at` `part` `index` `hold` | the use key, from close by; `accepted: false` when the game refuses |
| `give` | `item` `count` | puts an item into the inventory |
| `build` | `item` `at` `yaw` `on` `finish=false` | builds for free, only where the game's own preview is blue, else its reason; `on=<key>`: only if it would stand on that thing; `finish=false` leaves the blueprint |
| `dismantle` | `key tool` | takes apart by the call the dismantle tool ends with, `tool=petrol`: the petrol one's; the parts fly to the player |
| `cable` | `a` `b` `kind` (Electric) | lays a cable between two sockets; also Data, Water, Petrol, Oxygen |
| `unplug` | `key` `end=a` or `b` | takes one end out |
| `plug` | `key` `socket` | puts the loose end in |
| `chat` | `text` | says something to the others |
| `save` | | host: saves the world |
| `lua` | `file` | runs a Lua file in the game; what it returns is the answer; one that takes time: see `C.lua` in `rig.lua` |
| `log` | `grep` `lines` (40) | the last lines of this game's mod log |

Items are named by their asset path, as `state` lists them, for example `/Game/Data/Assets/Modules/DA_Item_Module_LargeBattery.DA_Item_Module_LargeBattery`.

`compare [radius=20] [within=50] [at=x,y,z] [class=...] [guest=guest2]` lists the objects only the host has, those only the guest has, and those more than `within` cm apart. Around the host unless `at` says otherwise; the guest has to be near enough to have the place loaded. Give a change a second or two to arrive. Things on a moving boat are always some way apart.

## From a script

```python
import time
import rig                      # in bench\
host, guest = rig.Game("host"), rig.Game("guest")
made = guest.do("build", item="/Game/Data/Assets/Modules/DA_Item_Module_LargeBattery.DA_Item_Module_LargeBattery")
time.sleep(2)
assert made["key"] in [o["key"] for o in host.do("near", at=made["key"], radius=2)["list"]]
```

A refusal raises `rig.RigError`.

## With an AI

Start the rig yourself, then give your agent this, in the project folder:

```
Read bench/RIG-AI.md and follow it. Host and guest are running.
TASK: when the guest presses the switch <key>, does it change at the host too?
End with the report.
```

[RIG-AI.md](RIG-AI.md) holds the rules, the commands, a real example and the form of the report. A good task names one thing to test, who does it, and the keys or items it needs. Look at the answers behind a PASS before you rely on it.

The agent has to run **on the PC with the game** and be allowed to run commands there. One that works in the cloud cannot reach the game.

| Agent | |
|---|---|
| Claude Code, Codex, Freebuff or another coding agent | the way to go |
| A local model | the last resort, when none of these is an option |

Tested with Claude Opus 5.6 (every command) and, as the local one, Qwen4 35B-A3B in OpenCode. The local model did a simple task (a switch, pressed from both sides) right in two and a half minutes. In a harder one it did every step right and then read an answer wrong. We do not know the smallest model that works; it must at least be able to call tools. Ours ran on a second computer, as the games need the graphics card. Codex and Freebuff were not tried yet: tell us how it went.

## What it cannot show

- All copies use one Steam account and the LAN. Steam invites, Steam connections, and what tells players apart by their Steam ID (a guest's own inventory) need a second person.
- Delay, and how smoothly things run: everything is on one PC.
- `build`, `give` and `cable` go past the tool in the hand. A fault in aiming or placing does not show.

## Adding a command

The game side is a function `C.<name>(a)` in `rig.lua`, the line that says what it takes is in `COMMANDS` in `rig.py`; `luatests\test_rig.py` fails when one of them is missing. Only call functions of the game that are known to work, with the argument types the mod uses: a wrong one ends the game, and `pcall` does not catch that.
